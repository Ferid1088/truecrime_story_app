"""The targeted repair of a person's name that the adaptation wrote like another word (Sarah Mayhew as «سارة مايو», where مايو is the month May). The corrected spelling replaces the wrong one only in a paragraph where the
wrong spelling is the person's name, not the word on its own: the wrong spelling is the full name as the name map lists it (first and last word), so the month in «من مايو» is never touched. The result is a new spoken
version that keeps the perspective data (turns, genders, voices) with the name map corrected, so labels and later checks use the new spelling; `changed` lists the paragraphs whose text is new, so the voice stage
re-voices those and reuses the cached take of every other paragraph (`spoken_lineage`)."""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.agents.story import save_story_version, stored_sections, structure_without_text
from app.audiodrama.film_perspective import KEPT
from app.db.models import Case, StoryVersion
from app.documentary import film_integrity


class NameRepair:
    def __init__(self, name: str, wrong: str, right: str):
        self.name, self.wrong, self.right = name, wrong, right

    def paragraphs(self, version: StoryVersion) -> dict[tuple[str, int], str]:
        """{(beat, paragraph number): the corrected text} for every paragraph that holds the wrong spelling."""
        found: dict[tuple[str, int], str] = {}
        for section in stored_sections(version):
            for number, text in enumerate(section["text"].split("\n\n"), 1):
                if self.wrong in text:
                    found[(section["id"], number)] = text.replace(self.wrong, self.right)
        return found

    def repair(self, db: Session, case: Case, master: StoryVersion, version: StoryVersion) -> tuple[StoryVersion, list[tuple[str, int]]]:
        fixed = self.paragraphs(version)
        struct = json.loads(version.narrative_structure)
        meta = struct["perspective"]
        if not fixed and meta["names"].get(self.name) == self.right:
            return version, []
        meta = {**meta, "names": {**meta["names"], self.name: self.right}}
        sections = [{"id": s["id"], "text": "\n\n".join(fixed.get((s["id"], n), p) for n, p in enumerate(s["text"].split("\n\n"), 1))} for s in stored_sections(version)]
        saved = save_story_version(
            db, case, structure_without_text(json.loads(master.narrative_structure or "{}")), sections, "\n\n".join(s["text"] for s in sections), 0.0, None, "not_evaluated", json.loads(version.critic_notes or "{}"),
            version.language, None, kind="spoken", writer_prompt="audiodrama/film_name_repair", master_version_id=master.id, native_quality_score=version.native_quality_score,
            semantic_consistency_score=version.semantic_consistency_score, factual_consistency_score=version.factual_consistency_score,
            extra_structure={**{k: struct[k] for k in KEPT if k in struct}, "perspective": meta, "perspective_source_version_id": struct.get("perspective_source_version_id"),
                             "adapted_from_version_id": struct.get("adapted_from_version_id"), "name_repair": {"from": version.id, "changed": [list(p) for p in sorted(fixed)], "name": self.name, "wrong": self.wrong, "right": self.right}})
        saved = film_integrity.ensure_disclosure(db, case, master, saved, version.language)
        film_integrity.assert_clean(db, case, saved, version.language)
        return saved, sorted(fixed)
