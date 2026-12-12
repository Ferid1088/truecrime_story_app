"""The call-to-action in the voice stage: the story map of the film, the planned moment, the spoken block spliced into the narration and every later
time of the narration moved back by its length.

`insert` works on the structures the voice stage has just built (the pieces to concatenate, the timeline blocks, the words, the sentences, the beat spans)
and changes them in place. A film that gets no call-to-action (no approved wording for its language, no story map, a pilot, a short film, no allowed
line) is left exactly as it was and the reason is returned for the manifest."""

from __future__ import annotations

import json
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.db.models import StoryVersion
from app.documentary.audio_director import latest_audio_plan
from app.documentary.blueprint import latest_blueprint
from app.documentary.detective_board import board_cards_for, latest_board_plan
from app.engagement.block import CtaBlockMaker
from app.engagement.planner import Beat, EngagementPlanner, beats_from_blueprint, busy_stretches

SHIFT_KEYS = ("start", "end")


def beat_of(block: dict) -> str:
    return str(block.get("section_id") or "").split(".")[0]


@dataclass
class StoryMap:
    beats: list[Beat]
    board_cards: list[dict]
    blueprint_id: int


def blueprint_row(db: Session, story_version_id: int):
    """The blueprint of the story version, or of its master (a film in another language is told from the English master's blueprint)."""
    row = latest_blueprint(db, story_version_id)
    version = db.get(StoryVersion, story_version_id)
    if row is None and version is not None and version.master_version_id:
        row = latest_blueprint(db, version.master_version_id)
    return row if row is not None and row.status != "invalid" else None


def story_map(db: Session, story_version_id: int, language: str, blocks: list[dict]) -> StoryMap | None:
    row = blueprint_row(db, story_version_id)
    if row is None:
        return None
    spans: dict[str, tuple[float, float]] = {}
    for b in blocks:
        beat = beat_of(b)
        lo, hi = spans.get(beat, (b["start"], b["end"]))
        spans[beat] = (min(lo, b["start"]), max(hi, b["end"]))
    gaps = {beat_of(b): b["pause_after_ms"] / 1000 for b in blocks}          # the pause after each beat's last block, as the narration really has it
    cues, pauses = {}, {}
    audio = latest_audio_plan(db, row.id)
    for b in (json.loads(audio.plan_json or "{}").get("beats") or []) if audio else []:
        after = b.get("after") or {}
        cues[b["beat_id"]], pauses[b["beat_id"]] = after.get("type"), float(after.get("seconds") or 0.0)
    blueprint = json.loads(row.blueprint_json or "{}")
    beats = beats_from_blueprint({**blueprint, "beats": [b for b in blueprint.get("beats") or [] if b["id"] in spans]},
                                 ai_config.words_per_minute_for(language), cues, pauses, spans)
    for beat in beats:
        beat.gap = gaps.get(beat.beat_id, beat.gap)
    cards = (board_cards_for(latest_board_plan(db, row.id), language) or {}).get("cards") or []
    return StoryMap(beats, cards, row.id)


def logo_end_after_cold_open(db: Session, blueprint_id: int, beats: list[Beat], language: str) -> float | None:
    """The earliest the logo sequence can end (the same estimate the detective timeline uses): after a cold open it plays in the gap after the first beat."""
    from app.documentary.chapters import cards_for, latest_chapter_plan
    from app.db.models import EditorialBlueprint
    from app.documentary.film_variant import logo_seconds

    cards = cards_for(latest_chapter_plan(db, blueprint_id), language)
    blueprint = db.get(EditorialBlueprint, blueprint_id)
    seconds = logo_seconds(db, blueprint.case_id, language) if blueprint is not None else None
    if not (cards.get("cold_open") and seconds and beats):
        return None
    return beats[0].end + seconds + ai_config.chapters.logo_hold_seconds


def _shift(rows: list[dict], at: float, d: float) -> None:
    for r in rows:
        if r.get("start") is not None and r["start"] >= at - 1e-6:
            for k in SHIFT_KEYS:
                if r.get(k) is not None:
                    r[k] = round(r[k] + d, 3)


def engagement_windows(manifest: dict) -> dict:
    """What the film script carries for the renderer: when the subscribe card is on screen (script["engagement"]), taken from the narration's manifest."""
    info = manifest.get("engagement") or {}
    return {"windows": [{"start": info["start"], "end": info["end"]}] if info.get("placed") else []}


class EngagementStage:
    def __init__(self, db: Session | None, maker: CtaBlockMaker | None = None):
        self.db = db
        self.cfg = ai_config.engagement_settings()
        self.maker = maker or CtaBlockMaker()

    async def insert(self, *, language: str, story_version_id: int, pieces: list[str], after_block: list[int], timeline_blocks: list[dict],
                     words: list[dict], sentences: list[dict], beat_spans: dict[str, dict], sample_rate: int) -> dict:
        """Returns what the manifest records: {"placed": False, "why": ...} or {"placed": True, "start", "end", "seconds", "after_beat", "why", "text", ...}.
        `after_block[i]`: how many pieces there are once block i and the pause after it are in `pieces` (the splice point)."""
        wording = self.cfg.usable_wording(language)
        if not self.cfg.enabled or wording is None:
            return {"placed": False, "why": f"no approved call-to-action wording for {language}"}
        if self.db is None:
            return {"placed": False, "why": "no database session: the story's blueprint cannot be read"}
        story = story_map(self.db, story_version_id, language, timeline_blocks)
        if story is None:
            return {"placed": False, "why": "the story has no valid editorial blueprint"}
        busy = busy_stretches(story.beats, story.board_cards, logo_end_after_cold_open(self.db, story.blueprint_id, story.beats, language),
                              ai_config.detective_board.min_gap_after_logo_seconds)
        audio = await self.maker.make(language)
        plan = EngagementPlanner(self.cfg).plan(story.beats, language, audio.seconds, busy)
        if plan.moment is None:
            return {"placed": False, "why": "; ".join(plan.warnings)}
        index = max(i for i, b in enumerate(timeline_blocks) if beat_of(b) == plan.moment.after_beat)
        if sample_rate != self.cfg.narrator.sample_rate:
            raise RuntimeError("the call-to-action and the narration are not at the same sample rate")
        block = timeline_blocks[index]
        start, d = plan.moment.start, audio.seconds
        pieces.insert(after_block[index], str(audio.wav))
        for rows in (timeline_blocks, words, sentences, list(beat_spans.values())):
            _shift(rows, start - 1e-3, d)
        text = wording.text
        sentences.append({"speech": text, "display": text, "level": None, "start": round(start + audio.speech_start, 3), "end": round(start + audio.speech_end, 3),
                          "block_id": "cta"})          # the subtitles are made from the sentences: the spoken call-to-action is read too
        sentences.sort(key=lambda sn: sn["start"])
        return {"placed": True, "after_beat": plan.moment.after_beat, "after_block": block["block_id"], "start": start, "end": round(start + audio.active_seconds, 3),
                "block_seconds": d, "silence_after_voice_seconds": self.cfg.block.silence_after_voice_seconds, "score": plan.moment.score, "why": plan.moment.why, "text": text,
                "status": wording.status, "wav": str(audio.wav), "characters_paid": audio.characters_paid, "sound_eur_assumed": audio.sound_eur_assumed}
