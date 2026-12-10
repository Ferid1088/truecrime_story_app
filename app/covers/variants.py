"""The stored covers of a case: what the platforms receive as a cover. The owner makes every cover and hands it to the app (owner order 2026-12-10, `covers/owner_supply.py`); the app only stores it and uses it.

One cover per language and key: the 16:9 film cover (key "long", shape "film") and the 9:16 reel cover of each Short (key C1, C2, shape "reel"). A CoverVariant row is one version of it; the newest approved version is the
cover. Rows of the shapes feed and grid and the proposed, rejected or superseded versions of cases made before the hand-over stay in the database untouched and are never uploaded."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy.orm import Session

from app.db.models import CoverVariant
from app.documentary import storage

LABELS = {"reel": "Reel 9:16", "film": "Film 16:9"}


def shape_of(key: str) -> str:
    """The shape a platform takes as the cover of a key: the 16:9 film cover for "long", the 9:16 reel cover for a Short."""
    return "film" if key == "long" else "reel"


def approved_cover(db: Session, case_id: int, language: str, key: str) -> CoverVariant | None:
    """The approved cover for a key (the newest approved version): the 16:9 film cover for "long", the 9:16 reel cover for a Short. None when there is none or its picture is gone."""
    row = (db.query(CoverVariant).filter_by(case_id=case_id, language=language, cover_key=key, shape=shape_of(key), status="approved").order_by(CoverVariant.version.desc()).first())
    if row is None or not storage.resolve(row.file_path).is_file():
        return None
    return row


def file_of_ref(db: Session, ref: str | None) -> Path | None:
    """The picture of a cover reference a publication holds (`film:{id}` or `reel:{id}`, see `approved_cover`), when that cover is approved and its file is there; None for any other reference."""
    shape, _, ident = (ref or "").partition(":")
    if shape not in LABELS or not ident.isdigit():
        return None
    row = db.get(CoverVariant, int(ident))
    picture = storage.resolve(row.file_path) if row is not None and row.status == "approved" and row.shape == shape else None
    return picture if picture is not None and picture.is_file() else None
