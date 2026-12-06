"""The drama screenplay as a version of the case: kind "drama", written from the story plan and the English final, so the app lists it with the case's other texts."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.agents.story import save_story_version
from app.audiodrama.models import Script
from app.audiodrama.source import CaseSource
from app.db.models import Case, StoryVersion

DRAMA = "drama"


def save_drama(db: Session, case: Case, source: CaseSource, text: str, script: Script, language: str, notes: dict) -> StoryVersion:
    """Stored as a ready version of kind "drama" (the text is the screenplay in the Drehbuch format) under the English final it was written from; the notes (cost, models, length)
    are kept with it. Nothing is voiced or mixed from it until the owner has listened to the dry takes."""
    row = save_story_version(
        db, case, {"title": script.title}, [{"id": "full", "text": text}], text, 0.0, None, "not_evaluated",
        {"quality_gates": {"pass": True}, "audiodrama": {"lines": len(script.lines()), "scenes": len(script.scenes), "plan_id": source.plan_id, **notes}},
        language, kind=DRAMA, master_version_id=source.final_id)
    row.story_plan_id = source.plan_id
    db.commit()
    return row
