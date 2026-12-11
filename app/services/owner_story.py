"""The story the owner wrote himself (owner order 2026-12-11: "if I give the English final story, the app saves it and just searches pictures and films for it").

`OwnerStory.submit` stores the text as the case's approved English final (kind `final`, approved by the owner, source `owner-written`) and derives the case's fact sheet from the story itself with ONE model call, booked
to the case. The story is the source of truth: nothing verifies it against research, corrects it, drops a fact of it or adds one that is not in it; the sources of the case serve only to find pictures, videos and audio
and their provenance. No research, story plan, story writing or fact verification runs for such a case (the autopilot's research and text phases are done as soon as the facts and the approved final exist). The code checks
that judge no fact stay: the text must be long enough and free of stray paste artifacts; discouraged words and the length estimate are reported on the version, never used to change the text."""

from __future__ import annotations

import json
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.agents.runner import run_agent
from app.agents.story import current_evidence_fingerprint
from app.core.ai_config import ai_config
from app.covers import title_rules
from app.db.models import Case, Fact, StoryVersion
from app.documentary.film_length import estimate_film_minutes, max_minutes
from app.language_pipeline.lengths import minutes_of
from app.providers.generation import get_generation_provider
from app.services.tracking import stamp_run, track_run
from app.utils import text_hash, utc_now

FACT_MARK = "owner_story"            # Fact.evidence_strength of a fact derived from the owner's story
FACT_SCHEMA = {"facts": [{"claim": "...", "category": "timeline|person|evidence|investigation|legal|context", "disputed": False, "event_date": "YYYY-MM-DD or null",
                          "narrative_value": "fact|timeline|human_detail|...", "supporting_text": "a sentence copied exactly from the story", "quote_status": "verified_direct|null",
                          "speaker": "name or null", "people": ["..."], "locations": ["..."]}]}


class OwnerStoryError(ValueError):
    """The story cannot be taken in; the reason is for the owner."""


@dataclass
class Submitted:
    version: StoryVersion
    facts: int
    dropped_facts: int


def is_owner_story(version: StoryVersion | None) -> bool:
    return version is not None and (json.loads(version.critic_notes or "{}").get("owner_story") or {}).get("source") == ai_config.owner_story.source_label


def owner_story_of(db: Session, case_id: int) -> StoryVersion | None:
    """The case's live owner-written final, or None."""
    rows = (db.query(StoryVersion).filter(StoryVersion.case_id == case_id, StoryVersion.kind == "final", StoryVersion.status != "retired")
            .order_by(StoryVersion.id.desc()).all())
    return next((row for row in rows if is_owner_story(row)), None)


class OwnerStory:
    def __init__(self, db: Session, gen=None):
        self.db = db
        self.cfg = ai_config.owner_story
        self.gen = gen or get_generation_provider()

    # -- the checks that judge no fact --------------------------------------------------------------------------------------
    def check(self, case: Case, text: str) -> dict:
        language = ai_config.language_pipeline.draft_language
        if case.language != language:
            raise OwnerStoryError(f"the owner's story is the case's {language} final; this case's language is {case.language!r}")
        words = len(text.split())
        if words < self.cfg.min_words:
            raise OwnerStoryError(f"the story has {words} words, fewer than the {self.cfg.min_words} the app takes in")
        stray = [mark for mark in self.cfg.stray_artifacts if mark in text]
        if stray:
            raise OwnerStoryError("the text holds pasted artifacts that are not part of a story: " + ", ".join(repr(s) for s in stray))
        paragraphs = [p for p in text.split("\n\n") if p.strip()]
        opening = " ".join(paragraphs[0].split()).lower()
        own_disclosure = " ".join(paragraphs[0].split()) if all(m.lower() in opening for m in self.cfg.disclosure_markers) else None
        return {"opening_disclosure": own_disclosure, "words": words, "paragraphs": len(paragraphs), "minutes_speech_only": minutes_of(text, language),
                "discouraged_words": sorted({hit["word"].lower() for hit in title_rules.discouraged(text, language)})}

    # -- the fact sheet: one model call, from the story only ------------------------------------------------------------------
    async def _facts(self, case: Case, title: str, text: str) -> tuple[list[dict], int]:
        user = json.dumps({"case": title, "story": text, "max_facts": self.cfg.max_facts, "output_schema": FACT_SCHEMA}, ensure_ascii=False)
        with track_run(self.db, case.id, "Owner story facts", input_summary=f"story words={len(text.split())}") as run:
            data, res = await run_agent("owner_story.facts", self.gen, user)
            stamp_run(run, res, "fact_extractor")
            flat = " ".join(text.split())
            kept, dropped = [], 0
            for item in (data or {}).get("facts") or []:
                span = " ".join(str(item.get("supporting_text") or "").split())
                if not str(item.get("claim") or "").strip() or not span or span not in flat:
                    dropped += 1                  # a fact whose support is not found in the story's own words is not stored
                    continue
                kept.append({**item, "supporting_text": span})
            run.output_summary = f"facts={len(kept)} dropped={dropped}"
        if not kept:
            raise OwnerStoryError("no fact of the story could be listed")
        return kept[: self.cfg.max_facts], dropped

    def _replace_facts(self, case: Case, facts: list[dict]) -> None:
        old = self.db.query(Fact).filter(Fact.case_id == case.id).all()
        if any(f.evidence_strength != FACT_MARK for f in old):
            raise OwnerStoryError("the case already has facts from research: an owner story is given to a case before any research")
        for row in old:
            self.db.delete(row)
        for item in facts:
            people, places = [str(x) for x in item.get("people") or []], [str(x) for x in item.get("locations") or []]
            self.db.add(Fact(
                case_id=case.id, claim=str(item["claim"]).strip(), original_language="en", category=str(item.get("category") or "general"),
                confidence=self.cfg.fact_confidence, source_ids_json="[]", disputed=bool(item.get("disputed")),
                event_date=item.get("event_date") or None, narrative_value=item.get("narrative_value"), evidence_strength=FACT_MARK,
                supporting_text=item["supporting_text"], quote_status=item.get("quote_status") or None, speaker=item.get("speaker") or None,
                people_json=json.dumps(people, ensure_ascii=False), locations_json=json.dumps(places, ensure_ascii=False)))
        self.db.commit()

    # -- the story ------------------------------------------------------------------------------------------------------------
    async def submit(self, case: Case, title: str, text: str, film_max_minutes: float | None = None) -> Submitted:
        text = text.replace("\r\n", "\n").strip()
        title = " ".join(title.split())
        if not title:
            raise OwnerStoryError("the story needs a title")
        checks = self.check(case, text)
        facts, dropped = await self._facts(case, title, text)
        self._replace_facts(case, facts)
        if film_max_minutes is not None:
            case.film_max_minutes = film_max_minutes
        language = ai_config.language_pipeline.draft_language
        for row in self.db.query(StoryVersion).filter(StoryVersion.case_id == case.id, StoryVersion.kind == "final", StoryVersion.language == language,
                                                      StoryVersion.status != "retired"):
            row.status, row.is_best = "retired", False             # an earlier text of the case: the owner's story is its one story now
            for made in self.db.query(StoryVersion).filter(StoryVersion.master_version_id == row.id, StoryVersion.status != "archived"):
                made.status = "archived"                            # what was made from it (spoken versions) is superseded, kept as history
        now = utc_now()
        number = (self.db.query(StoryVersion).filter(StoryVersion.case_id == case.id).count()) + 1
        row = StoryVersion(
            case_id=case.id, version=number, kind="final", language=language, narrative_angle=json.dumps({"title": title}, ensure_ascii=False),
            story_text=text, text_hash=text_hash(text), status="ready", is_best=True, approved_by=self.cfg.approved_by, approved_at=now,
            minutes=checks["minutes_speech_only"], cost_eur=0.0, generation_provider=None, generation_model=None)
        row.narrative_structure = json.dumps({
            "title": title, "sections": [{"id": "full", "words": checks["words"], "text": text}], "structured": False,
            "evidence_fingerprint": None, "pipeline": {"stage": "final", "scope": "language", "owner_written": True, "plan_id": None}}, ensure_ascii=False)
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        struct = json.loads(row.narrative_structure)
        struct["evidence_fingerprint"] = current_evidence_fingerprint(self.db, case.id)
        row.narrative_structure = json.dumps(struct, ensure_ascii=False)
        film = estimate_film_minutes(row)
        row.critic_notes = json.dumps({
            "owner_story": {"source": self.cfg.source_label, "submitted_at": now.isoformat(), "facts": len(facts), "facts_dropped_unsupported_by_the_text": dropped,
                            "film_estimate_minutes_before_spoken_text": film, "film_max_minutes": max_minutes(case), **checks},
            "approval": {"by": self.cfg.approved_by, "at": now.isoformat()}}, ensure_ascii=False)
        self.db.commit()
        return Submitted(row, len(facts), dropped)
