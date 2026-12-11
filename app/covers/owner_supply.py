"""The covers the owner makes and hands to the app (owner order 2026-12-10: the app produces no cover and no cover text). `supply` checks a finished image file against the covers' specifications
(config covers.owner_supply: a readable JPEG or PNG, 16:9 for the film cover (key "long"), 9:16 for a Short's reel cover (C1, C2), a minimum size and a byte limit), saves it as a JPEG under
data/cases/<id>/covers/<language>/ and records it as a new approved version (CoverVariant, approved by the owner, evidence "owner-supplied file"); the approved version before it becomes `superseded` and keeps its
file. Nothing is cropped or stretched: a file of the wrong shape is refused with the reason. Nothing is sent to a platform here."""

from __future__ import annotations

import hashlib
import json
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy.orm import Session

from app.core.ai_config import OwnerCoverShape, ai_config
from app.covers import case_languages as CL
from app.covers import service as SV
from app.covers import variants as V
from app.db.models import Case, CoverVariant
from app.documentary import storage
from app.utils import utc_now


class SupplyError(ValueError):
    """`reason` is a short code the interface shows (unknown_language, unknown_key, too_large, not_an_image, wrong_format, wrong_shape, too_small, too_heavy)."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


def keys() -> list[str]:
    """The covers of a language: the film's and one for each Short clip."""
    return ["long", *ai_config.creative_pack.clip_keys]


def _spec(key: str) -> OwnerCoverShape:
    cfg = ai_config.covers_settings().owner_supply
    return cfg.long if key == "long" else cfg.short


def _open(data: bytes) -> tuple[Image.Image, str]:
    cfg = ai_config.covers_settings().owner_supply
    if len(data) > cfg.max_upload_bytes:
        raise SupplyError("too_large", f"The file is {len(data)} bytes; at most {cfg.max_upload_bytes} are accepted.")
    try:
        image = Image.open(BytesIO(data))
        image.load()
    except (UnidentifiedImageError, OSError) as exc:
        raise SupplyError("not_an_image", "The file is not a readable image.") from exc
    if image.format not in cfg.accepted_formats:
        raise SupplyError("wrong_format", f"The file is {image.format}; {' or '.join(cfg.accepted_formats)} is accepted.")
    return ImageOps.exif_transpose(image).convert("RGB"), image.format


def _checked(image: Image.Image, key: str) -> None:
    spec, tolerance = _spec(key), ai_config.covers_settings().owner_supply.aspect_tolerance
    wanted = spec.aspect[0] / spec.aspect[1]
    if abs(image.width / image.height - wanted) / wanted > tolerance:
        raise SupplyError("wrong_shape", f"The picture is {image.width}x{image.height}; the cover of {key} is {spec.aspect[0]}:{spec.aspect[1]} (nothing is cropped or stretched by the app).")
    if image.width < spec.min_width or image.height < spec.min_height:
        raise SupplyError("too_small", f"The picture is {image.width}x{image.height}; the cover of {key} is at least {spec.min_width}x{spec.min_height}.")


def _jpeg(image: Image.Image, key: str) -> bytes:
    """The picture as a JPEG within the byte limit: the quality goes down from the configured start to the configured minimum; a picture that still does not fit is refused, never shrunk."""
    cfg, spec = ai_config.covers_settings().owner_supply, _spec(key)
    for quality in range(cfg.stored_quality_start, cfg.stored_quality_min - 1, -4):
        out = BytesIO()
        image.save(out, "JPEG", quality=quality, optimize=True)
        if out.tell() <= spec.max_bytes:
            return out.getvalue()
    raise SupplyError("too_heavy", f"The picture does not fit {spec.max_bytes} bytes even at JPEG quality {cfg.stored_quality_min}.")


def supply(db: Session, case: Case, language: str, key: str, data: bytes, filename: str = "") -> CoverVariant:
    """Check, store and approve the owner's cover for (language, key): a new version, the older approved one superseded."""
    if language not in CL.languages_of(db, case):
        raise SupplyError("unknown_language", f"{language} is not a language of the films.")
    if key not in keys():
        raise SupplyError("unknown_key", f"{key} is not a cover key; the keys are {', '.join(keys())}.")
    image, source_format = _open(data)
    _checked(image, key)
    shape = V.shape_of(key)
    jpeg = _jpeg(image, key)
    newest = db.query(CoverVariant).filter_by(case_id=case.id, language=language, cover_key=key, shape=shape).order_by(CoverVariant.version.desc()).first()
    version = (newest.version if newest else 0) + 1
    path = SV.covers_dir(case.id, language) / f"owner_{key}_{shape}_v{version}.jpg"
    path.write_bytes(jpeg)
    try:
        for older in db.query(CoverVariant).filter_by(case_id=case.id, language=language, cover_key=key, shape=shape, status="approved").all():
            older.status = "superseded"
        row = CoverVariant(case_id=case.id, language=language, cover_key=key, shape=shape, version=version, status="approved", file_path=storage.rel(path) or "",
                           file_hash=hashlib.sha256(jpeg).hexdigest(), width=image.width, height=image.height, approved_by="owner", approved_at=utc_now(),
                           evidence_json=json.dumps({"source": "owner-supplied file", "original_name": filename, "original_format": source_format, "original_bytes": len(data)}, ensure_ascii=False))
        db.add(row)
        db.commit()
    except Exception:
        db.rollback()
        path.unlink(missing_ok=True)
        raise
    return row


def view(row: CoverVariant) -> dict:
    return {"id": row.id, "key": row.cover_key, "shape": row.shape, "label": V.LABELS.get(row.shape, row.shape), "version": row.version, "status": row.status, "width": row.width, "height": row.height,
            "image_url": f"/api/cover-variants/{row.id}/image", "approved_by": row.approved_by, "approved_at": row.approved_at.isoformat() if row.approved_at else None,
            "source": json.loads(row.evidence_json or "{}").get("source"), "created_at": row.created_at.isoformat() if row.created_at else None}


def overview(db: Session, case: Case) -> dict:
    """For every language and key: the approved cover (None when there is none) and the number of versions kept."""
    languages = []
    for language in CL.languages_of(db, case):
        covers = []
        for key in keys():
            approved = V.approved_cover(db, case.id, language, key)
            versions = db.query(CoverVariant).filter_by(case_id=case.id, language=language, cover_key=key, shape=V.shape_of(key)).count()
            spec = _spec(key)
            covers.append({"key": key, "label": "Full film" if key == "long" else f"Short {key[1:]}", "aspect": f"{spec.aspect[0]}:{spec.aspect[1]}", "shape": spec.shape,
                           "approved": view(approved) if approved else None, "versions": versions})
        languages.append({"language": language, "covers": covers})
    return {"case_id": case.id, "languages": languages}
