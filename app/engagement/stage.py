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
from app.engagement.planner import Beat, EngagementPlanner, beats_from_blueprint, busy_stretches
from app.engagement.voice import CtaVoice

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
    cues, pauses = {}, {}
    audio = latest_audio_plan(db, row.id)
    for b in (json.loads(audio.plan_json or "{}").get("beats") or []) if audio else []:
        after = b.get("after") or {}
        cues[b["beat_id"]], pauses[b["beat_id"]] = after.get("type"), float(after.get("seconds") or 0.0)
    blueprint = json.loads(row.blueprint_json or "{}")
    beats = beats_from_blueprint({**blueprint, "beats": [b for b in blueprint.get("beats") or [] if b["id"] in spans]},
                                 ai_config.words_per_minute_for(language), cues, pauses, spans)
    cards = (board_cards_for(latest_board_plan(db, row.id), language) or {}).get("cards") or []
    return StoryMap(beats, cards, row.id)


def logo_end_after_cold_open(db: Session, blueprint_id: int, beats: list[Beat], language: str) -> float | None:
    """The earliest the logo sequence can end (the same estimate the detective timeline uses): after a cold open it plays in the gap after the first beat."""
    from app.documentary.chapters import cards_for, latest_chapter_plan
    from app.documentary.intros import intro_seconds

    cards = cards_for(latest_chapter_plan(db, blueprint_id), language)
    seconds = intro_seconds(language)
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
    def __init__(self, db: Session | None, voice: CtaVoice | None = None):
        self.db = db
        self.cfg = ai_config.engagement_settings()
        self.voice = voice or CtaVoice()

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
        plan = EngagementPlanner(self.cfg).plan(story.beats, language, busy)
        if plan.moment is None:
            return {"placed": False, "why": "; ".join(plan.warnings)}
        index = max(i for i, b in enumerate(timeline_blocks) if beat_of(b) == plan.moment.after_beat)
        spoken = await self.voice.render_async(language)
        sr = ai_config.loudness.sample_rate
        if sr != self.cfg.narrator.sample_rate or sample_rate != sr:
            raise RuntimeError("the call-to-action and the narration are not at the same sample rate")
        block = timeline_blocks[index]
        start = round(block["end"] + block["pause_after_ms"] / 1000, 3)
        d = round(spoken.seconds, 3)
        pieces.insert(after_block[index], str(spoken.wav))
        for rows in (timeline_blocks, words, sentences, list(beat_spans.values())):
            _shift(rows, start, d)
        sentences.append({"speech": wording.text, "display": wording.text, "level": None, "start": start, "end": round(start + d, 3), "block_id": "cta"})       # the subtitles are made from the sentences: the spoken call-to-action is read too
        sentences.sort(key=lambda sentence: sentence["start"])
        window = max(d, self.cfg.animation.fade_in_seconds + self.cfg.animation.fade_out_seconds + 1.0)       # the card is on at least as long as its fades need
        return {"placed": True, "after_beat": plan.moment.after_beat, "after_block": block["block_id"], "start": start, "end": round(start + window, 3), "seconds": d,
                "score": plan.moment.score, "why": plan.moment.why, "text": wording.text, "status": wording.status, "wav": str(spoken.wav),
                "characters_paid": spoken.characters if spoken.paid else 0}
