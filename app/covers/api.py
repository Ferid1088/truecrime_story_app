"""The routes of the cover review: the covers of a language with their proposals (the titles) and the owner's change of a title. The pictures of the covers are made in the three-shape
review (covers/variants_api.py): the host's picture, the title and, when the owner chose one, the photo of the person. Only an approved cover goes into the upload plan."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.covers import compose as C
from app.covers import proposals as P
from app.covers import variants as CV
from app.db.base import get_db
from app.db.models import Case, CoverProposal

router = APIRouter()


class ChangeIn(BaseModel):
    title: str




def _case(db: Session, case_id: int) -> Case:
    case = db.get(Case, case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found")
    return case


def _language(language: str) -> str:
    if language not in ai_config.covers_settings().themes:
        raise HTTPException(status_code=404, detail=f"No cover theme for {language}")
    return language


def _row(db: Session, case: Case, language: str, key: str) -> CoverProposal:
    row = P.current(db, case.id, language).get(key)
    if row is None:
        raise HTTPException(status_code=404, detail=f"No proposal for the cover {key}")
    return row


def cover_view(db: Session, case: Case, row: CoverProposal) -> dict:
    """The proposal (title, status) and, when a cover made in the three-shape style is approved for this key, its picture. No other kind of cover exists."""
    made = CV.approved_cover(db, case.id, row.language, row.cover_key)
    return {**P.view(row), "preview_url": None, "approved_url": f"/api/cover-variants/{made.id}/image" if made is not None else None}


def overview(db: Session, case: Case, language: str) -> dict:
    found = P.current(db, case.id, language)
    cfg = ai_config.covers_settings()
    return {"case_id": case.id, "language": language, "look": cfg.themes[language].look, "expected": 1 + cfg.shorts_per_episode, "covers": [cover_view(db, case, r) for r in found.values()],
            "platform_cover_ways": {k: v.get("cover_status") for k, v in cfg.platforms.items()}, "safe_zones": cfg.safe_zones["status"]}


@router.get("/api/cases/{case_id}/covers/summary")
def summary(case_id: int, db: Session = Depends(get_db)):
    """For every language: how many of its covers are proposed, open, approved or skipped, against the 1 + shorts_per_episode it has."""
    case = _case(db, case_id)
    expected = 1 + ai_config.covers_settings().shorts_per_episode
    out = {}
    for language in ai_config.covers_settings().themes:
        rows = P.current(db, case.id, language).values()
        counts = {s: sum(1 for r in rows if r.status == s) for s in P.STATUSES}
        out[language] = {**counts, "missing": expected - len(list(rows))}
    return {"expected_per_language": expected, "languages": out}


@router.get("/api/cases/{case_id}/covers/{language}")
def get_covers(case_id: int, language: str, db: Session = Depends(get_db)):
    return overview(db, _case(db, case_id), _language(language))


@router.put("/api/cases/{case_id}/covers/{language}/{key}")
def change(case_id: int, language: str, key: str, body: ChangeIn, db: Session = Depends(get_db)):
    """The owner's title for a cover: a newer version (source owner)."""
    case = _case(db, case_id)
    row = _row(db, case, _language(language), key)
    title = body.title.strip()
    if problems := C.title_issues(title):
        raise HTTPException(status_code=422, detail=problems[0])
    new = CoverProposal(case_id=case.id, language=language, cover_key=key, kind=row.kind, version=row.version + 1, source="owner", status="proposed",
                        title=title, scene_prompt=row.scene_prompt, image_id=row.image_id, confidence=None, reason="chosen by the owner", validation_json=json.dumps({"issues": []}))
    db.add(new)
    db.commit()
    db.refresh(new)
    return cover_view(db, case, new)


@router.post("/api/cases/{case_id}/covers/{language}/{key}/skip")
def skip(case_id: int, language: str, key: str, db: Session = Depends(get_db)):
    case = _case(db, case_id)
    row = _row(db, case, _language(language), key)
    row.status = "skipped"
    db.commit()
    return cover_view(db, case, row)
