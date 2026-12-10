"""A film cover drawn again with a new text and nothing else changed (owner order 2026-12-10: same picture and layout, only the text).

The inputs of the live version are read back from what it stored: the host's plate (its outfit and pose, as the evidence names them), the person's photograph, the banner tag's subject and the
brush stroke's seed (`{case}-{language}-{key}`, as `variants.render` seeds it). Only the title and its key phrase are new. It draws locally (Pillow), makes no paid call, and writes a new
version of the cover (the old one and its file stay). `pixel_difference` measures what changed outside the text, which must be nothing."""

from __future__ import annotations

import hashlib
import json

import numpy as np
from PIL import Image
from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.covers import proposals as P
from app.covers import service as SV
from app.covers import triptych as T
from app.covers import variants as V
from app.db.models import CoverVariant, VisualAsset
from app.documentary import storage
from app.outfits.registry import OutfitRegistry

SHAPE = "film"
KEY = "long"


class RetextError(V.VariantError):
    pass


def _plate(evidence: dict):
    """The plate file of the stored version: the outfit and pose its evidence names, checked against the stored plate name."""
    source = evidence.get("host_picture") or {}
    if not source.get("outfit") or not source.get("pose"):
        raise RetextError("no_plate", "The version does not record which outfit and pose its plate came from.")
    plate = OutfitRegistry().resolve(source["outfit"]).poses[source["pose"]].path
    if plate.name != evidence.get("plate"):
        raise RetextError("plate_changed", f"The outfit's picture is now {plate.name}; the version was drawn with {evidence.get('plate')}.")
    return plate


def spliced(old: Image.Image, new: Image.Image, old_elements: dict, new_elements: dict) -> tuple[Image.Image, int]:
    """The new cover with every pixel outside the title's box (both boxes widened by `triptych.retext.keep_margin`) taken from the old one, and how many pixels that changed (they differ by more than 8 levels)."""
    margin = T.settings()["retext"]["keep_margin"]
    a, b = np.asarray(old.convert("RGB")), np.asarray(new.convert("RGB"))
    keep = np.ones(a.shape[:2], dtype=bool)
    for x, y, w, h in (old_elements["title"], new_elements["title"]):
        keep[max(0, y - margin):y + h + margin, max(0, x - margin):x + w + margin] = False
    differing = int(((np.abs(a.astype(np.int16) - b.astype(np.int16)).max(axis=2) > 8) & keep).sum())
    return Image.fromarray(np.where(keep[..., None], a, b)), differing


def retext(db: Session, variant_id: int, title: str, highlight: str | None = None, *, approve: bool = True) -> CoverVariant:
    """A new film cover version from version `variant_id` with `title` (and its key phrase). Approved at once (the owner ordered the new text) unless `approve` is false."""
    old = db.get(CoverVariant, variant_id)
    if old is None or old.shape != SHAPE or old.cover_key != KEY:
        raise RetextError("not_a_film_cover", "Only a film cover can be drawn again here.")
    evidence = json.loads(old.evidence_json or "{}")
    photo = db.get(VisualAsset, old.photo_asset_id) if old.photo_asset_id else None
    if old.photo_asset_id and photo is None:
        raise RetextError("photo_gone", "The photograph of the version is gone.")
    proposal = next((p for p in P.current(db, old.case_id, old.language).values() if p.cover_key == KEY and p.title == title), None)
    if proposal is None:
        raise RetextError("no_proposal", "The new text must be the film cover's current proposal first (the text review stores it).")
    chosen = (highlight or T.key_phrase(title, old.language)).strip()
    made = T.compose_set(old.language, title, _plate(evidence), storage.ROOT / ai_config.channels[old.language].logo, highlight=chosen, subject=old.subject_name or None, shapes=(SHAPE,),
                         photo=storage.resolve(photo.local_path) if photo else None, seed=f"{old.case_id}-{old.language}-{KEY}")[SHAPE]
    with Image.open(storage.resolve(old.file_path)) as live:
        image, replaced = spliced(live, made["image"], json.loads(old.elements_json), made["elements"])
    version = V._next_version(db, old.case_id, old.language, KEY, SHAPE)
    path = SV.covers_dir(old.case_id, old.language) / f"tri_{KEY}_{SHAPE}_v{version}.jpg"
    image.save(path, "JPEG", quality=92, optimize=True)
    row = CoverVariant(case_id=old.case_id, language=old.language, cover_key=KEY, shape=SHAPE, version=version, status="proposed", proposal_id=proposal.id, title=title, highlight=chosen,
                       subject_name=old.subject_name, photo_asset_id=old.photo_asset_id, file_path=storage.rel(path) or "", file_hash=hashlib.sha256(path.read_bytes()).hexdigest(),
                       width=image.width, height=image.height, elements_json=json.dumps(made["elements"]), problems_json=json.dumps(made["problems"], ensure_ascii=False),
                       evidence_json=json.dumps({**evidence, "title_status": proposal.status, "title_source": proposal.source, "measured": made["metrics"], "retext_of": old.id, "pixels_taken_from_the_live_cover": replaced, "paid_calls": 0}, ensure_ascii=False))
    db.add(row)
    db.commit()
    if approve:
        V.approve(db, row.id, actor="owner order 2026-12-10", acknowledge_rights=True)
    return row


def pixel_difference(old: Image.Image, new: Image.Image, old_elements: dict, new_elements: dict, margin: int = 0) -> dict:
    """What differs between two covers outside the title's box (the union of both boxes, widened by `margin` pixels for the soft shadow behind the words): {changed_pixels, share, max_difference, size}."""
    a, b = np.asarray(old.convert("RGB"), dtype=np.int16), np.asarray(new.convert("RGB"), dtype=np.int16)
    if a.shape != b.shape:
        raise RetextError("size", f"The covers differ in size: {old.size} and {new.size}.")
    keep = np.ones(a.shape[:2], dtype=bool)
    for x, y, w, h in (old_elements["title"], new_elements["title"]):
        keep[max(0, y - margin):y + h + margin, max(0, x - margin):x + w + margin] = False
    delta = np.abs(a - b).max(axis=2)
    outside = delta[keep]
    return {"changed_pixels": int((outside > 0).sum()), "share": round(float((outside > 0).mean()), 6), "max_difference": int(outside.max()) if outside.size else 0, "size": list(old.size)}
