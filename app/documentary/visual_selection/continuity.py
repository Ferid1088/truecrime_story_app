"""The continuity registry: recurring places and characters keep one visual reference. A generated asset records its continuity key and style
anchor in `spec_json.visual_selection`; a later segment of the same place reuses that asset (or, when a new angle is justified, the same anchor)."""

from __future__ import annotations

import json
import re

from sqlalchemy.orm import Session

from app.db.models import VisualAsset
from app.documentary.visual_selection.settings import settings


def continuity_key(kind: str, name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_")
    return f"{settings()['continuity']['key_prefix']}:{kind}:{slug}"


class Registry:
    """key -> the generated assets that already show it, with their anchors. Built from the case's assets; decisions made in one planning
    pass are added so a place that returns later in the same plan reuses the first reconstruction."""

    def __init__(self, entries: dict[str, list[dict]] | None = None):
        self.entries = entries or {}

    @classmethod
    def load(cls, db: Session, case_id: int) -> Registry:
        reg = cls()
        rows = db.query(VisualAsset).filter(VisualAsset.case_id == case_id, VisualAsset.provider == "generated").order_by(VisualAsset.id).all()
        for a in rows:
            meta = json.loads(a.spec_json or "{}").get("visual_selection") or {}
            if meta.get("continuity_key"):
                reg.add(meta["continuity_key"], {"asset_code": a.asset_code, "category": meta.get("category"), "anchor": meta.get("anchor") or {}})
        return reg

    def add(self, key: str, entry: dict) -> None:
        self.entries.setdefault(key, []).append(entry)

    def lookup(self, key: str, category: str | None = None) -> dict | None:
        """The first reconstruction of this key (of the same category when one is asked for): the asset to reuse."""
        for e in self.entries.get(key, []):
            if category is None or e.get("category") == category:
                return e
        return None

    def anchor(self, key: str) -> dict | None:
        first = (self.entries.get(key) or [None])[0]
        return first["anchor"] if first else None


def new_anchor(segment_period: str | None, setting: str | None, conditions: str | None) -> dict:
    cfg = settings()["continuity"]
    return {"setting": setting, "period": segment_period, "conditions": conditions, "grade": cfg["default_grade"]}
