"""The routes of the Persian review page: the last cases with Persian texts, one case's Persian film title, cover texts and Short texts with the approved photographs to choose from for each cover, the owner's
choice of photographs, and his approval, which releases the Persian texts, makes the Persian covers and writes every other language's texts from them."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.tasks import spawn
from app.covers import photo_gate as PG
from app.covers import source_texts as ST
from app.covers import text_gate as TG
from app.covers import variants as V
from app.db.base import SessionLocal, get_db
from app.db.models import Case, CoverProposal, VisualAsset
from app.shortform import pack as PK

router = APIRouter(tags=["persian-review"])
LAST = 5


class PhotosIn(BaseModel):
    assignment: dict[str, int]          # {cover key ("long", "C1" ...): approved photograph id}


def _case(db: Session, case_id: int) -> Case:
    case = db.get(Case, case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found")
    return case


def _gen():
    from app.naming.api import _gen as provider

    return provider()


PERSON_TYPES = ("person", "portrait_person")


def _photos(db: Session, people: list[dict]) -> list[dict]:
    """Every photograph of a person that a cover may show (the app's own rule, `variants.cleared`), once, the first person's first: not a document or a place."""
    out: list[dict] = []
    for person in people:
        for p in person["photos"]:
            asset = db.get(VisualAsset, p["asset_id"])
            if asset is None or asset.subject_type not in PERSON_TYPES or not V.cleared(asset)[0] or any(o["asset_id"] == asset.id for o in out):
                continue
            out.append({"asset_id": asset.id, "person": person["name"], "code": p["code"], "image_url": p["image_url"], "width": p["width"], "height": p["height"],
                        "face_ok": bool((p.get("face") or {}).get("ok")), "face_note": (p.get("face") or {}).get("why")})
    return out


def _state_of(db: Session, case: Case) -> str:
    status = TG.status(db, case, PK.source_language())
    if status["released"]:
        return "approved"
    return "changed" if status["changed_since_release"] else "waiting"


@router.get("/api/persian-review/cases")
def cases(q: str = "", db: Session = Depends(get_db)):
    """The last five cases that have Persian texts; with a search word, every case whose name contains it (at most twenty)."""
    source = PK.source_language()
    with_texts = {row[0] for row in db.query(CoverProposal.case_id).filter(CoverProposal.language == source).distinct()}
    query = db.query(Case).filter(Case.id.in_(with_texts)).order_by(Case.id.desc())
    if q.strip():
        query = query.filter(Case.canonical_title.ilike(f"%{q.strip()}%"))
    rows = query.limit(20 if q.strip() else LAST).all()
    return {"cases": [{"id": c.id, "title": c.canonical_title, "status": c.status, "review": _state_of(db, c)} for c in rows]}


@router.get("/api/cases/{case_id}/persian-review")
def review(case_id: int, db: Session = Depends(get_db)):
    case = _case(db, case_id)
    source = PK.source_language()
    status = TG.status(db, case, source)
    items = {(i["kind"], i["key"]): i for i in status["items"]}
    chosen = PG.status(db, case.id)["assignment"]
    covers = [{"key": key, "label": "Full film" if key == "long" else f"Short {n}",
               "title": items.get(("film_title", "film") if key == "long" else ("short_title", key)),
               "cover_text": items.get(("cover_text", key)), "photo_asset_id": chosen.get(key)} for n, key in enumerate(PG.KEYS)]
    people = V.subject_candidates(db, case, source)
    photos = _photos(db, people)
    return {"case": {"id": case.id, "title": case.canonical_title, "status": case.status}, "language": source, "review": _state_of(db, case), "released_at": status["released_at"], "covers": covers,
            "photos": photos, "propagation": ST.state(db, case.id)}


@router.put("/api/cases/{case_id}/persian-review/photos")
def photos(case_id: int, body: PhotosIn, db: Session = Depends(get_db)):
    case = _case(db, case_id)
    try:
        return PG.record_assignment(db, case, "owner", body.assignment, PK.source_language())
    except PG.PhotoGateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


async def _write_others(case_id: int) -> None:
    db = SessionLocal()
    try:
        case = db.get(Case, case_id)
        await ST.propagate(db, case, _gen())
    except ST.SourceTextsError:
        raise
    finally:
        db.close()


@router.post("/api/cases/{case_id}/persian-review/approve")
def approve(case_id: int, db: Session = Depends(get_db)):
    """The owner approves the Persian texts exactly as they are: they are released, the Persian covers are made with his photographs, and every other language's texts are written from them (in the background)."""
    case = _case(db, case_id)
    source = PK.source_language()
    try:
        released = TG.release(db, case, source, "owner")
    except TG.TextError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    made = PG.make_for_language(db, case, source)
    spawn(_write_others(case.id), name=f"texts-from-{source}-{case.id}")
    return {"released": released["released"], "covers": made, "propagation": {"state": "running"}}
