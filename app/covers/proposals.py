"""The rows of the covers' texts: a cover is a title (a hook of the configured number of words) of the film or of a Short, in one language. Nothing here approves; the pictures are made
and approved in the three-shape review (covers/variants.py)."""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.db.models import CoverProposal

STATUSES = ("proposed", "open", "approved", "skipped")


def keys_of(clip_keys: list[str]) -> list[str]:
    """The covers of a language: the long film's and one for each short clip."""
    return ["long", *sorted(clip_keys)]


def current(db: Session, case_id: int, language: str) -> dict[str, CoverProposal]:
    """The newest row of every cover of a language."""
    rows = db.query(CoverProposal).filter(CoverProposal.case_id == case_id, CoverProposal.language == language).order_by(CoverProposal.id.desc()).all()
    found: dict[str, CoverProposal] = {}
    for row in rows:
        found.setdefault(row.cover_key, row)
    return {key: found[key] for key in keys_of([k for k in found if k != "long"]) if key in found}


def view(row: CoverProposal) -> dict:
    return {"id": row.id, "case_id": row.case_id, "language": row.language, "key": row.cover_key, "kind": row.kind, "version": row.version, "source": row.source,
            "status": row.status, "title": row.title, "scene_prompt": row.scene_prompt, "image_id": row.image_id, "confidence": row.confidence, "reason": row.reason,
            "validation": json.loads(row.validation_json or "{}")}
