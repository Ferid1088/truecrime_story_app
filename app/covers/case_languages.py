"""The languages the texts and covers of one case are made in: the creative pack's languages (config `creative_pack.languages`), then the optional production languages the
case is produced in (a film job or an Autopilot run of the case names them: Swedish only for Autopilot2 cases and the cases the owner names, owner order 2026-12-11)."""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.db.models import AutopilotRun, Case, DocumentaryJob


def optional_languages_of(db: Session, case: Case) -> list[str]:
    """The optional production languages some film job or run of the case names, in the config's order."""
    named: set[str] = set()
    for (raw,) in db.query(DocumentaryJob.languages_json).filter(DocumentaryJob.case_id == case.id):
        named.update(json.loads(raw))
    for (raw,) in db.query(AutopilotRun.languages_json).filter(AutopilotRun.case_id == case.id):
        named.update(json.loads(raw))
    return [code for code in ai_config.multilingual.optional_production_languages if code in named]


def languages_of(db: Session, case: Case) -> list[str]:
    return [*ai_config.creative_pack.languages, *optional_languages_of(db, case)]
