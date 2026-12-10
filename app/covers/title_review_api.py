"""The routes of the title review page: the last cases with English texts, one case's English film title, Short titles and description, and the owner's approval, which releases the English texts and writes every
other language's texts from them. Covers and cover texts are not part of the review: the owner makes them and hands them to the app (`covers/owner_supply.py`)."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.ai_config import ai_config
from app.covers import source_texts as ST
from app.covers import text_gate as TG
from app.db.base import SessionLocal, get_db
from app.db.models import Case, ShortClip
from app.shortform import pack as PK

router = APIRouter(tags=["title-review"])
LAST = 5


def _case(db: Session, case_id: int) -> Case:
    case = db.get(Case, case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found")
    return case


def _gen():
    from app.naming.api import _gen as provider

    return provider()


def _state_of(db: Session, case: Case) -> str:
    status = TG.status(db, case, PK.source_language())
    if status["released"]:
        return "approved"
    return "changed" if status["changed_since_release"] else "waiting"


@router.get("/api/title-review/cases")
def cases(q: str = "", db: Session = Depends(get_db)):
    """The last five cases that have English texts plus the pinned cases (config covers.title_review_pinned_case_ids); with a search word, every case whose name contains it (at most twenty)."""
    source = PK.source_language()
    with_texts = {row[0] for row in db.query(ShortClip.case_id).filter(ShortClip.language == source).distinct()}
    query = db.query(Case).filter(Case.id.in_(with_texts)).order_by(Case.id.desc())
    if q.strip():
        rows = query.filter(Case.canonical_title.ilike(f"%{q.strip()}%")).limit(20).all()
    else:
        rows = query.limit(LAST).all()
        pinned = ai_config.covers_settings().title_review_pinned_case_ids
        shown = {c.id for c in rows}
        rows += query.filter(Case.id.in_([i for i in pinned if i not in shown])).all()
    return {"cases": [{"id": c.id, "title": c.canonical_title, "status": c.status, "review": _state_of(db, c)} for c in rows]}


@router.get("/api/cases/{case_id}/title-review")
def review(case_id: int, db: Session = Depends(get_db)):
    case = _case(db, case_id)
    source = PK.source_language()
    status = TG.status(db, case, source)
    items = {(i["kind"], i["key"]): i for i in status["items"]}
    titles = [{"key": key, "label": "Full film" if key == "long" else f"Short {key[1:]}", "title": items.get(("film_title", "film") if key == "long" else ("short_title", key))}
              for key in ("long", *ai_config.creative_pack.clip_keys)]
    return {"case": {"id": case.id, "title": case.canonical_title, "status": case.status}, "language": source, "review": _state_of(db, case), "released_at": status["released_at"], "titles": titles,
            "description": items.get(("description", "film")), "propagation": ST.state(db, case.id)}


async def _write_others(case_id: int) -> None:
    db = SessionLocal()
    try:
        case = db.get(Case, case_id)
        await ST.propagate(db, case, _gen())
    except ST.SourceTextsError:
        raise
    finally:
        db.close()


@router.post("/api/cases/{case_id}/title-review/approve")
async def approve(case_id: int, background: BackgroundTasks, db: Session = Depends(get_db)):
    """The owner approves the English texts exactly as they are: they are released and every other language's texts are written from them (in the background)."""
    case = _case(db, case_id)
    source = PK.source_language()
    released = TG.status(db, case, source)
    if not released["released"]:
        try:
            released = await run_in_threadpool(TG.release, db, case, source, "owner")
        except TG.TextError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    propagation = ST.state(db, case.id)
    if propagation["state"] not in ("running", "done", "done_with_errors"):
        background.add_task(_write_others, case.id)
        propagation = {"state": "running"}
    return {"released": released["released"], "propagation": propagation}
