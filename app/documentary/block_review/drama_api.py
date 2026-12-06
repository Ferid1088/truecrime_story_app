"""The routes of the hand review of an audio drama's voices (Farsi review > Audio drama voices): the blocks are the lines of the drama version."""

from __future__ import annotations

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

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
