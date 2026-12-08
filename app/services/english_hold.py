"""The one-time hold after an English film (owner order 2026-12-08).

The owner arms it; when the next English film finishes the hold turns on and nothing new starts until he releases it with one call. Then it is used up and the normal flow resumes.
State lives in one `app_settings` row, so a restart keeps it: `armed` (waiting for an English film), `held` (that film finished: everything below is held), `released` (used up).

What is held while `held`: the worker claims no film job and no Shorts job, drives no autopilot run, a run that is already being driven makes no new step, and nothing is published or approved
for publication. What is not held: a job that is already running finishes; the rows that its end queues (Shorts) wait unclaimed until the release. Nothing here deletes or cancels anything."""

from __future__ import annotations

import json
import logging

from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.db.models import AppSetting
from app.utils import utc_now

log = logging.getLogger(__name__)

KEY = "control:english_film_hold"
ARMED, HELD, RELEASED = "armed", "held", "released"


class HoldError(ValueError):
    pass


def _row(db: Session) -> dict:
    row = db.get(AppSetting, KEY)
    return json.loads(row.value_json) if row is not None else {"state": None}


def _save(db: Session, data: dict) -> dict:
    row = db.get(AppSetting, KEY) or AppSetting(key=KEY)
    row.value_json, row.updated_at = json.dumps(data), utc_now()
    db.add(row)
    db.commit()
    return status(db)


def status(db: Session) -> dict:
    data = _row(db)
    state = data.get("state")
    return {"state": state, "holding": state == HELD, "message": ai_config.autopilot_settings().english_film_hold_message if state == HELD else None,
            **{k: v for k, v in data.items() if k != "state"}}


def holding(db: Session) -> bool:
    return _row(db).get("state") == HELD


def arm(db: Session, actor: str) -> dict:
    """Wait for the next finished English film. A hold that is on is not armed again (release it first)."""
    if holding(db):
        raise HoldError("The hold is on: release it first.")
    return _save(db, {"state": ARMED, "armed_by": actor, "armed_at": utc_now().isoformat()})


def trip(db: Session, case_id: int, job_id: int, languages: list[str]) -> dict | None:
    """Called when a film job has finished: the hold turns on only when it is armed and the film is the English one. Returns the new status, or None when nothing changed."""
    data = _row(db)
    if data.get("state") != ARMED or ai_config.language_pipeline.draft_language not in languages:
        return None
    log.warning("English film of case %s (job %s) finished: everything new is held until the owner releases the hold", case_id, job_id)
    return _save(db, {**data, "state": HELD, "case_id": case_id, "job_id": job_id, "held_at": utc_now().isoformat()})


def release(db: Session, actor: str) -> dict:
    data = _row(db)
    if data.get("state") != HELD:
        raise HoldError("There is no hold to release.")
    return _save(db, {**data, "state": RELEASED, "released_by": actor, "released_at": utc_now().isoformat()})


def disarm(db: Session, actor: str) -> dict:
    data = _row(db)
    if data.get("state") != ARMED:
        raise HoldError("The hold is not armed.")
    return _save(db, {**data, "state": RELEASED, "released_by": actor, "released_at": utc_now().isoformat(), "disarmed": True})
