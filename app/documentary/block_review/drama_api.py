"""The routes of the hand review of an audio drama's voices (Farsi review > Audio drama voices): the blocks are the lines of the drama version."""

from __future__ import annotations

from fastapi import Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.audiodrama.parser import ScriptError
from app.db.base import get_db
from app.db.models import StoryVersion
from app.documentary.block_review import drama_review as DR
from app.documentary.block_review import service as S
from app.documentary.block_review.routes import build_router

BASE = "drama-voice-review"
router = build_router(BASE, DR.DRAMA, DR, DR.lines_of, finishable=True)


@router.get("/api/cases/{case_id}/audio-drama")
def audio_drama(case_id: int, language: str = "fa", db: Session = Depends(get_db)):
    """The newest drama version of the case in a language (the review page opens its voices), or 404."""
    version = (db.query(StoryVersion).filter(StoryVersion.case_id == case_id, StoryVersion.kind == DR.DRAMA, StoryVersion.language == language,
                                              StoryVersion.status != "archived").order_by(StoryVersion.id.desc()).first())
    if version is None:
        raise HTTPException(status_code=404, detail="This case has no audio drama in this language")
    review = S.get_review(db, version, DR.DRAMA)
    return {"version_id": version.id, "language": language, "review_status": review.status if review else None}


class LineIn(BaseModel):
    """What can be changed of one line: only the fields that are sent. An empty tone or tag means none; an empty voice means the role's own."""

    text: str | None = None
    tone: str | None = None
    tag: str | None = None
    role: str | None = None
    voice: str | None = None
    perspective: str | None = None
    interrupted: bool | None = None


class NewLineIn(BaseModel):
    role: str
    text: str
    tone: str = ""
    tag: str = ""
    voice: str = ""


def _review(db: Session, version_id: int):
    version = db.get(StoryVersion, version_id)
    review = S.get_review(db, version, DR.DRAMA) if version else None
    if review is None:
        raise HTTPException(status_code=409, detail="Open the review of the drama voices first")
    return review


def _guard(call):
    try:
        return call()
    except S.ReviewError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except ScriptError as e:
        raise HTTPException(status_code=422, detail=f"the screenplay would not be readable: {e}") from e


@router.put(f"/api/documentary/versions/{{version_id}}/{BASE}/blocks/{{block_id}}/line")
def edit_line(version_id: int, block_id: str, body: LineIn, db: Session = Depends(get_db)):
    """Changes one line in the screenplay (role, tone, tag, voice, perspective, words with their performance markers, cut-off dash). The page reads the review again."""
    _guard(lambda: DR.edit_fields(db, _review(db, version_id), block_id, body.model_dump(exclude_unset=True)))
    return {"ok": True}


@router.delete(f"/api/documentary/versions/{{version_id}}/{BASE}/blocks/{{block_id}}")
def delete_line(version_id: int, block_id: str, db: Session = Depends(get_db)):
    _guard(lambda: DR.delete_block(db, _review(db, version_id), block_id))
    return {"ok": True}


@router.post(f"/api/documentary/versions/{{version_id}}/{BASE}/blocks/{{block_id}}/restore")
def restore_line(version_id: int, block_id: str, db: Session = Depends(get_db)):
    _guard(lambda: DR.restore_block(db, _review(db, version_id), block_id))
    return {"ok": True}


@router.post(f"/api/documentary/versions/{{version_id}}/{BASE}/blocks/{{block_id}}/after")
def add_line(version_id: int, block_id: str, body: NewLineIn, db: Session = Depends(get_db)):
    block = _guard(lambda: DR.add_block_after(db, _review(db, version_id), block_id, body.model_dump()))
    return {"ok": True, "block_id": block.block_id}
