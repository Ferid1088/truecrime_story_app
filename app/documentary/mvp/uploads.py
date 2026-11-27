"""What the owner added to a case (photos, scans, videos), listed at once and independent of the planner: a photo or a video the owner supplies is on the review page the moment
it is uploaded, with what the app did with it so far. The review list itself shows only what the planner offered for a picture need; this list never hides an upload."""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.db.models import MvpCandidate, VisualAsset
from app.documentary.mvp import owner_photos as OP
from app.documentary.visuals import pieces as PC

VIDEO_UPLOAD = "upload"                 # `VisualAsset.found_during` of a video the owner supplied


def uploads_of(db: Session, case_id: int) -> list[dict]:
    """The owner's photos and videos of the case, newest first; a video's pieces are counted under their source."""
    rows = (db.query(VisualAsset)
            .filter(VisualAsset.case_id == case_id, VisualAsset.found_during.in_([OP.UPLOAD, VIDEO_UPLOAD]),
                    VisualAsset.file_removed_at.is_(None))
            .order_by(VisualAsset.id.desc()).all())
    return [item for a in rows if (item := _item(db, a)) is not None]


def _item(db: Session, a: VisualAsset) -> dict | None:
    if a.asset_type == "photo":
        kind, state = "photo", _photo_state(db, a)
    elif PC.is_source(a):
        kind, state = "video", _video_state(db, a)
    else:
        return None                     # a piece of an uploaded video: listed under its source
    return {"id": a.id, "asset_code": a.asset_code, "kind": kind, "title": a.title, "caption": a.caption, "state": state,
            "thumbnail_url": f"/api/visuals/{a.id}/file?thumb=1", "created_at": a.created_at}


def _photo_state(db: Session, a: VisualAsset) -> str:
    cands = db.query(MvpCandidate).filter(MvpCandidate.visual_asset_id == a.id).all()
    waiting = sum(c.final_status == "needs_review" for c in cands)
    if waiting:
        return f"waiting in Not sure for your decision ({waiting} picture need{'s' if waiting != 1 else ''})"
    approved = sum(c.final_status == "approved" for c in cands)
    if approved:
        return f"you approved it for {approved} picture need{'s' if approved != 1 else ''}"
    if cands:
        return "you rejected it"
    return "kept in the case's library; the planner has no picture needs yet, it is offered in Not sure the moment it has"


def _video_state(db: Session, a: VisualAsset) -> str:
    pieces = PC.pieces_of(db, a)
    if pieces:
        waiting = db.query(MvpCandidate).filter(MvpCandidate.visual_asset_id.in_([p.id for p in pieces]), MvpCandidate.final_status == "needs_review").count()
        return (f"cut by meaning into {len(pieces)} piece{'s' if len(pieces) != 1 else ''}; "
                + (f"{waiting} waiting in Not sure for your decision" if waiting else "each is checked frame by frame before a film may use it"))
    error = (json.loads(a.spec_json or "{}")).get("segment_error")
    return f"not cut: {error} (use Cut again in the Visual Library)" if error else "being cut by meaning"
