"""Autopilot2's HTTP surface: check, submit, list, view and start."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api import deps
from app.autopilot2.service import Autopilot2, Autopilot2Error, Submission
from app.core.ai_config import ai_config
from app.db.base import get_db
from app.db.models import Case
from app.documentary.film_length import max_minutes
from app.providers.generation.base import GenerationError
from app.services.owner_story import OwnerStoryError

router = APIRouter()


class SubmitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=300)
    resolution_status: str
    story: str
    sources: str = ""
    location: str | None = None
    incident_date: str | None = None
    people: list[str] = []
    film_max_minutes: float | None = Field(default=None, gt=0, le=240)
    film_variant: str | None = None
    start: bool = True
    force: bool = False


def _own_case(db: Session, case_id: int) -> Case:
    case = db.get(Case, case_id)
    if case is None or case.origin != ai_config.autopilot2.origin:
        raise HTTPException(status_code=404, detail="Not an Autopilot2 case")
    return case


@router.get("/api/autopilot2/config")
def autopilot2_config():
    cfg = ai_config.autopilot2
    return {"resolution_statuses": cfg.resolution_statuses, "source_categories": sorted(cfg.source_categories), "max_source_lines": cfg.max_source_lines,
            "default_film_max_minutes": float(ai_config.documentary.max_film_minutes), "min_words": ai_config.owner_story.min_words, "phases": cfg.phases,
            "film_variants": cfg.film_variants, "default_film_variant": cfg.default_film_variant}


@router.post("/api/autopilot2/check")
def check_autopilot2(payload: SubmitRequest, db: Session = Depends(get_db)):
    try:
        checked = Autopilot2(db).check(Submission(**payload.model_dump()))
    except Autopilot2Error as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"title": checked["title"], "story": checked["story"], "sources": checked["sources"]}


@router.post("/api/autopilot2/cases", status_code=201)
async def submit_autopilot2(payload: SubmitRequest, db: Session = Depends(get_db)):
    await deps.require_generation_authorized()
    try:
        return await Autopilot2(db).submit(Submission(**payload.model_dump()))
    except (Autopilot2Error, OwnerStoryError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except GenerationError as exc:
        raise HTTPException(status_code=502, detail={"code": exc.kind, "message": str(exc)}) from exc


@router.get("/api/autopilot2/cases")
def list_autopilot2_cases(db: Session = Depends(get_db)):
    return {"cases": Autopilot2(db).cases()}


@router.get("/api/autopilot2/cases/{case_id}")
def get_autopilot2_case(case_id: int, db: Session = Depends(get_db)):
    case = _own_case(db, case_id)
    return {**Autopilot2(db).view(case), "film_max_minutes_effective": max_minutes(case)}


@router.post("/api/autopilot2/cases/{case_id}/start", status_code=201)
def start_autopilot2_case(case_id: int, db: Session = Depends(get_db)):
    case = _own_case(db, case_id)
    try:
        Autopilot2(db).start(case)
    except Autopilot2Error as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return Autopilot2(db).view(case)


@router.post("/api/autopilot2/cases/{case_id}/adopt")
def adopt_case_into_autopilot2(case_id: int, db: Session = Depends(get_db)):
    case = db.get(Case, case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found")
    try:
        return Autopilot2(db).adopt(case)
    except Autopilot2Error as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
