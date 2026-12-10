"""The writer of a title, cover text or description that the code checks refused (or that does not exist yet): one new text from the approved English story, the refusal reason and the owner's name rule.
The writer judges nothing: whether a text stands is decided by the code checks of `text_gate.refusal` and by the owner on the Title Review page."""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.agents.runner import run_agent
from app.core.ai_config import ai_config
from app.covers import title_rules
from app.db.models import Case, StoryVersion
from app.services.tracking import stamp_run, track_run


class TextWriterError(RuntimeError):
    pass


def story_of(db: Session, case: Case) -> str:
    """The approved English story the writer relies on (cut to `text_writer.story_chars`)."""
    row = (db.query(StoryVersion).filter(StoryVersion.case_id == case.id, StoryVersion.kind == "final", StoryVersion.language == "en")
           .order_by(StoryVersion.id.desc()).first())
    if row is None or not (row.story_text or "").strip():
        raise TextWriterError(f"case {case.id} has no English final story to write its texts from")
    return row.story_text[:ai_config.covers_settings().text_writer.story_chars]


def direction(case_id: int) -> str:
    """The owner's own direction for the titles and cover texts of this case (`text_writer.case_directions`), or ''."""
    return ai_config.covers_settings().text_writer.case_directions.get(case_id, "")


async def rewrite(db: Session, case: Case, language: str, gen, item: dict, reason: str, others: list[str], limits: dict) -> str:
    """One new text for an item the code refused or that is empty (not stored, not checked)."""
    payload = {"language": language, "kind": item["kind"], "story": story_of(db, case), "owner_direction": direction(case.id), "name_rule": title_rules.name_rule(db, case), "discouraged_words": title_rules.discouraged_words(language), "dark_words": title_rules.dark_words(language) if item["kind"] == "description" else [], "refused_text": item["text"], "reason": reason, "limits": limits, "other_texts": others}
    with track_run(db, case.id, f"Text Writer ({language})", input_summary=item["label"]) as run:
        data, res = await run_agent("texts_theme_writer", gen, json.dumps(payload, ensure_ascii=False))
        stamp_run(run, res, ai_config.agents["texts_theme_writer"].role)
    raw = str((data or {}).get("text") or "")
    text = "\n\n".join(" ".join(p.split()) for p in raw.splitlines() if p.strip()) if item["kind"] == "description" else " ".join(raw.split())
    if not text:
        raise TextWriterError(f"the text writer gave no text for {item['label']}")
    return text
