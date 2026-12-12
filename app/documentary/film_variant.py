"""A case's film variant (owner order 2026-12-12): "with_opening" is the film with the opening block (hook, context text) and the channel logo at its start; "story_only" starts with the
story. The choice is stored on the case (`Case.film_variant`); Autopilot2 sets it when the owner submits a story, every other case keeps "with_opening"."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.db.models import Case

WITH_OPENING = "with_opening"
STORY_ONLY = "story_only"
VARIANTS = (WITH_OPENING, STORY_ONLY)


def variant_of(case: Case | None) -> str:
    return (case.film_variant if case is not None else None) or WITH_OPENING


def has_opening(case: Case | None) -> bool:
    """False for a film that starts with its story: no opening block and no logo in front of it."""
    return variant_of(case) == WITH_OPENING


def logo_seconds(db: Session, case_id: int, language: str) -> float | None:
    """The seconds of the channel logo at the film's start, None when the case's variant has none or the channel has no intro."""
    from app.documentary.intros import intro_seconds

    return intro_seconds(language) if has_opening(db.get(Case, case_id)) else None
