"""The routes of the covers the owner hands to the app (owner order 2026-12-10): what each language and Short has, the upload of a finished image, and the stored picture. The app makes no cover."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.core.files import serve as serve_file
from app.covers import owner_supply as OS
from app.db.base import get_db
from app.db.models import Case, CoverVariant, Publication
from app.documentary import storage

router = APIRouter(tags=["covers"])


def _case(db: Session, case_id: int) -> Case:
    case = db.get(Case, case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found")
    return case


@router.get("/api/cases/{case_id}/covers")
def covers(case_id: int, db: Session = Depends(get_db)):
    """Every language's film cover and Short covers: the approved one, or None while the owner has not handed one over (a publication without one waits)."""
    return OS.overview(db, _case(db, case_id))


@router.post("/api/cases/{case_id}/covers/{language}/{key}")
async def supply(case_id: int, language: str, key: str, file: UploadFile = File(...), replace_on_youtube: bool = Form(False), db: Session = Depends(get_db)):
    """The owner's finished cover for a language and a key ("long" for the film, C1 or C2 for a Short): checked, stored and approved as a new version. With `replace_on_youtube` the thumbnail of a video that is
    already on YouTube is replaced too (about 50 quota units)."""
    case = _case(db, case_id)
    try:
        row = OS.supply(db, case, language, key, await file.read(), file.filename or "")
    except OS.SupplyError as exc:
        raise HTTPException(status_code=404 if exc.reason in ("unknown_language", "unknown_key") else 422, detail={"message": str(exc), "reason": exc.reason}) from exc
    out = {"cover": OS.view(row), "youtube": None}
    if replace_on_youtube:
        out["youtube"] = await _replace_on_youtube(db, case, language, key)
    return out


async def _replace_on_youtube(db: Session, case: Case, language: str, key: str) -> dict:
    """The thumbnail of the YouTube video of this cover, when the video is on YouTube already: {publication_id, replaced} or the reason it was not."""
    from app.youtube_publishing.api import uploader_for
    from app.youtube_publishing.client import YouTubeError
    from app.youtube_publishing.oauth import OAuthError
    from app.youtube_publishing.uploader import Refused

    query = db.query(Publication).filter(Publication.case_id == case.id, Publication.language == language, Publication.platform == "youtube", Publication.kind == ("film" if key == "long" else "short"),
                                         Publication.status.in_(("published", "publish_uncertain")))
    pub = (query if key == "long" else query.filter(Publication.asset_key == key)).order_by(Publication.id.desc()).first()
    if pub is None:
        return {"replaced": False, "reason": "no published YouTube video for this cover"}
    try:
        await uploader_for(db, pub.id).replace_thumbnail(pub.id)
    except Refused as exc:
        return {"publication_id": pub.id, "replaced": False, "reason": f"{exc.reason}: {exc}"}
    except (OAuthError, YouTubeError) as exc:
        return {"publication_id": pub.id, "replaced": False, "reason": str(exc)}
    return {"publication_id": pub.id, "replaced": True}


@router.get("/api/cover-variants/{variant_id}/image")
def image(variant_id: int, db: Session = Depends(get_db)):
    row = db.get(CoverVariant, variant_id)
    path = storage.resolve(row.file_path) if row is not None and row.file_path else None
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="Image not found")
    return serve_file(path, "image/jpeg")
