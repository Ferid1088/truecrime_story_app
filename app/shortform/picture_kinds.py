"""What a picture of a case shows and whether the story reveals it late: the helpers the pictures of a Short use (`clip_pictures`)."""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.db.models import EditorialBlueprint, VisualAsset
from app.documentary.visuals.spoilers import late_reveals

IMAGE_TYPES = {"photo", "image"}


def _json(text, default):
    try:
        return json.loads(text) if text else default
    except (TypeError, ValueError):
        return default


def late_reveal_ids(db: Session, case_id: int) -> set[str]:
    row = (db.query(EditorialBlueprint)
           .filter(EditorialBlueprint.case_id == case_id, EditorialBlueprint.status != "invalid")
           .order_by(EditorialBlueprint.id.desc()).first())
    return late_reveals(_json(row.blueprint_json, {}) if row else {}, ai_config.short_clips_settings().video.late_reveal_opening_beats)


def asset_kind(a: VisualAsset) -> str:
    """victim | suspect | person | object | place | document | other."""
    ver = _json(a.verification_json, {})
    kind = str(ver.get("subject_type") or a.entity_type or a.subject_type or "other").lower()
    role = (a.asset_role or "").lower()
    if kind == "person" and role in ("victim", "suspect"):
        return role
    return kind if kind in ai_config.short_clips_settings().video.picture_kinds else ("place" if kind in ("landscape", "building", "map") else "other")
