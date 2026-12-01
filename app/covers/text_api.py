"""The routes of the text review (documentary > Persian texts): the texts of a language, the owner's correction of each, and the release that lets the covers be made."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.covers import photo_gate as PG
from app.covers import text_gate as TG
from app.covers import theme_gate as TH
from app.db.base import get_db
from app.db.models import Case

router = APIRouter(tags=["cover-texts"])


class TextIn(BaseModel):
    text: str
    revise_published: bool = False          # the explicit title revision of a film that is already published


class ReleaseIn(BaseModel):
    approved_by: str = "owner"


def _gen():
    from app.naming.api import _gen as provider

    return provider()


def _case(db: Session, case_id: int) -> Case:
    case = db.get(Case, case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found")
    return case


@router.get("/api/cases/{case_id}/texts/{language}")
def texts(case_id: int, language: str, db: Session = Depends(get_db)):
    return TG.status(db, _case(db, case_id), language)


@router.put("/api/cases/{case_id}/texts/{language}/{kind}/{key}")
async def correct(case_id: int, language: str, kind: str, key: str, body: TextIn, db: Session = Depends(get_db)):
    try:
        return await TG.edit_checked(db, _case(db, case_id), language, kind, key, body.text, _gen(), revise=body.revise_published)
    except (TG.TextError, TH.ThemeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/api/cases/{case_id}/texts/{language}/enforce")
async def enforce(case_id: int, language: str, db: Session = Depends(get_db)):
    """Judge every text against the owner's rule and write the refused ones again; the answer says what was judged, rewritten and what still fails."""
    case = _case(db, case_id)
    try:
        result = await TG.enforce(db, case, language, _gen())
    except TH.ThemeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {**result, "state": TG.status(db, case, language)}


@router.post("/api/cases/{case_id}/texts/{language}/release")
def release(case_id: int, language: str, body: ReleaseIn, db: Session = Depends(get_db)):
    case = _case(db, case_id)
    try:
        released = TG.release(db, case, language, body.approved_by)
    except TG.TextError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {**released, "covers": PG.make_for_language(db, case, language)}


@router.delete("/api/cases/{case_id}/texts/{language}/release")
def withdraw(case_id: int, language: str, db: Session = Depends(get_db)):
    return TG.withdraw(db, _case(db, case_id), language)
