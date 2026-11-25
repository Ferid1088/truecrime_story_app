"""The languages a case is researched in: the ones the owner ticked in the Discover tab when the case was found (kept in the discovery job's input), and the case's own language for a case that was not
found through Discover. There is no fixed list of languages for research."""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.db.models import Case, DiscoveryCandidate, ResearchJob


def languages_for(db: Session, case: Case) -> list[str]:
    """The research languages of the case, in the order the owner ticked them."""
    candidate = db.query(DiscoveryCandidate).filter(DiscoveryCandidate.case_id == case.id, DiscoveryCandidate.discovery_job_id.isnot(None)).order_by(DiscoveryCandidate.id.desc()).first()
    job = db.get(ResearchJob, candidate.discovery_job_id) if candidate is not None else None
    chosen = json.loads(job.input_json or "{}").get("languages") if job is not None else None
    return [lang for lang in dict.fromkeys(chosen or [])] or [case.language or "en"]
