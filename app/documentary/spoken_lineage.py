"""Where a repaired spoken version comes from. A gender or grammar repair (or a length condense) saves a new spoken version that differs from its parent in a few paragraphs only: the parent's voice direction and recorded takes
are still valid for every unchanged sentence, so the voice stages look for them there instead of directing and paying again."""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.db.models import StoryVersion

PARENT_KEYS = ("grammar_reviewed_from_version_id", "gender_repaired_from_version_id")


def parent_id(version: StoryVersion) -> int | None:
    """The spoken version this one was repaired from, or None."""
    struct = json.loads(version.narrative_structure or "{}")
    for key in PARENT_KEYS:
        if struct.get(key):
            return int(struct[key])
    repair = struct.get("gender_repair") or struct.get("length_fit") or struct.get("name_repair") or {}
    return int(repair["from"]) if repair.get("from") else None


def ancestors(db: Session, version: StoryVersion) -> list[StoryVersion]:
    """The versions this one was repaired from, nearest first (a repair of a repair has two)."""
    found: list[StoryVersion] = []
    current = version
    while (parent := parent_id(current)) is not None and parent not in {v.id for v in found} and parent != version.id:
        current = db.get(StoryVersion, parent)
        if current is None:
            break
        found.append(current)
    return found
