"""The owner's rule for the photograph on a cover: exactly ONE face is visible in it and that face is a woman's. The vision check is made once per photograph file and kept in the asset's spec
(by the file's hash); a photograph without a kept verdict, or whose verdict is "not passed", is never put on a cover.

A photograph that shows other faces beside ONE woman's is cut to her face (a new photograph of the case, `cover_crop_of` the original, that has to pass the same check): the owner can choose it for
a cover like any other."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging

from PIL import Image
from sqlalchemy.orm import Session

from app.agents.runner import run_agent
from app.core.ai_config import ai_config
from app.db.models import Case, VisualAsset
from app.documentary import storage
from app.documentary.mvp.media import checked_image
from app.documentary.visuals import images as IM
from app.providers.generation import get_generation_provider
from app.services.tracking import stamp_run, track_run

log = logging.getLogger(__name__)
KEY = "cover_face"
CROP = "cover_crop_of"


class FaceRuleError(RuntimeError):
    pass


def verdict(asset: VisualAsset) -> dict | None:
    """The kept verdict of this very file ({faces, face_is, female_faces, box, ok, why}), or None when it was not checked (or the file changed since)."""
    kept = json.loads(asset.spec_json or "{}").get(KEY)
    return kept if kept and kept.get("sha") == asset.sha256 and "female_faces" in kept else None


def passes(asset: VisualAsset) -> bool:
    kept = verdict(asset)
    return bool(kept and kept["ok"])


def _box(raw) -> list[float] | None:
    if not (isinstance(raw, list) and len(raw) == 4 and all(isinstance(v, (int, float)) for v in raw)):
        return None
    x0, y0, x1, y1 = (min(max(float(v), 0.0), 1.0) for v in raw)
    return [x0, y0, x1, y1] if x1 - x0 > 0.01 and y1 - y0 > 0.01 else None


async def inspect(db: Session, case: Case, asset: VisualAsset) -> dict:
    """Check one photograph (a kept verdict is returned as it is) and keep the answer."""
    if (kept := verdict(asset)) is not None:
        return kept
    payload = {"title": asset.title, "caption": asset.caption, "owner_note": asset.owner_note}
    image = IM.data_url(await checked_image(asset))
    with track_run(db, case.id, "Cover face check", input_summary=asset.asset_code) as run:
        data, res = await asyncio.wait_for(run_agent("covers.face_check", get_generation_provider(), json.dumps(payload, ensure_ascii=False), images=[image]),
                                           ai_config.mvp().call_timeout_s)
        stamp_run(run, res, ai_config.agents["covers.face_check"].role)
    if not isinstance(data, dict) or not isinstance(data.get("faces"), int) or not isinstance(data.get("ok"), bool) or not isinstance(data.get("female_faces"), int):
        raise FaceRuleError(f"the face check of {asset.asset_code} gave no usable answer")
    faces, face_is = data["faces"], str(data.get("face_is") or "unclear")
    answer = {"faces": faces, "face_is": face_is, "female_faces": data["female_faces"], "box": _box(data.get("female_face_box")) if data["female_faces"] == 1 else None,
              "ok": data["ok"] and faces == 1 and face_is == "female", "why": str(data.get("why") or "")[:200], "sha": asset.sha256}
    spec = json.loads(asset.spec_json or "{}")
    spec[KEY] = answer
    asset.spec_json = json.dumps(spec, ensure_ascii=False)
    db.commit()
    return answer


async def inspect_all(db: Session, case: Case, assets: list[VisualAsset]) -> dict[int, dict]:
    """The verdict of each photograph (checked now when it was not before)."""
    return {a.id: await inspect(db, case, a) for a in assets}


def crop_of(db: Session, original: VisualAsset) -> VisualAsset | None:
    """The photograph already cut from this one, when there is one."""
    return next((a for a in db.query(VisualAsset).filter(VisualAsset.case_id == original.case_id, VisualAsset.provider == "cover_crop").all()
                 if json.loads(a.spec_json or "{}").get(CROP) == original.id), None)


def window(size: tuple[int, int], box: list[float], margin: float, aspect: float) -> tuple[int, int, int, int]:
    """The crop window in pixels: the face box widened by `margin` of its size on every side, `aspect` wide per height, kept inside the image."""
    w, h = size
    cx, cy = (box[0] + box[2]) / 2 * w, (box[1] + box[3]) / 2 * h
    face_w, face_h = (box[2] - box[0]) * w, (box[3] - box[1]) * h
    height = max(face_h * (1 + 2 * margin), face_w * (1 + 2 * margin) / aspect)
    width = height * aspect
    scale = min(1.0, w / width, h / height)
    width, height = width * scale, height * scale
    left = min(max(cx - width / 2, 0.0), w - width)
    top = min(max(cy - height / 2, 0.0), h - height)
    return round(left), round(top), round(left + width), round(top + height)


async def crop_to_face(db: Session, case: Case, original: VisualAsset, entity_key: str) -> VisualAsset | None:
    """Cut a photograph that shows other faces beside ONE woman's down to her face: the first of the configured margins whose crop passes the rule is kept (a photograph of the case, chosen
    for the covers). None when the photograph cannot be cut (no single woman, or too small); an existing crop is returned as it is."""
    if (existing := crop_of(db, original)) is not None:
        return existing
    seen = await inspect(db, case, original)
    cfg = ai_config.covers_settings().face_rule
    if seen["ok"] or seen["female_faces"] != 1 or not seen["box"]:
        return None
    source = storage.resolve(original.local_path)
    with Image.open(source) as im:
        rgb = im.convert("RGB")
        for margin in cfg.margins:
            left, top, right, bottom = window(rgb.size, seen["box"], margin, cfg.aspect)
            if right - left < cfg.min_crop_width:
                continue
            code = f"{original.asset_code}_FACE"
            path = storage.ROOT / "data" / "cases" / str(case.id) / "visuals" / "photos" / f"{code}_{round(margin * 100)}.jpg"
            path.parent.mkdir(parents=True, exist_ok=True)
            rgb.crop((left, top, right, bottom)).save(path, "JPEG", quality=93)
            row = VisualAsset(case_id=case.id, asset_code=f"{code}_{round(margin * 100)}", asset_type="photo", title=f"{original.title} (her face)", asset_role=original.asset_role, provider="cover_crop",
                              rights_status=original.rights_status, rights_reason=original.rights_reason, license=original.license, credit=original.credit, source_name=original.source_name,
                              page_url=original.page_url, editorial_approved_by=original.editorial_approved_by, verification_status="verified", local_path=storage.rel(path), width=right - left,
                              height=bottom - top, sha256=hashlib.sha256(path.read_bytes()).hexdigest(), entities_json=json.dumps([entity_key]), entity_key=entity_key, cover_photo=True,
                              found_during="cover_crop", spec_json=json.dumps({CROP: original.id, "owner_people": [entity_key]}), human_override=False, has_original_audio=False,
                              story_functions_json="[]", reveals_json="[]")
            db.add(row)
            db.commit()
            if (await inspect(db, case, row))["ok"]:
                return row
            db.delete(row)
            db.commit()
            path.unlink(missing_ok=True)
    return None
