"""The owner's rule for the photographs of a Short: the vision check says how many faces are visible in a photograph and whether they are a woman's. The check is made once per photograph file and kept
in the asset's spec (by the file's hash, under the key `cover_face` of the verdicts made before the covers were handed over to the owner)."""

from __future__ import annotations

import asyncio
import json

from sqlalchemy.orm import Session

from app.agents.runner import run_agent
from app.core.ai_config import ai_config
from app.db.models import Case, VisualAsset
from app.documentary.mvp.media import checked_image
from app.documentary.visuals import images as IM
from app.providers.generation import get_generation_provider
from app.services.tracking import stamp_run, track_run

KEY = "cover_face"


class FaceRuleError(RuntimeError):
    pass


def verdict(asset: VisualAsset) -> dict | None:
    """The kept verdict of this very file ({faces, face_is, female_faces, box, ok, why}), or None when it was not checked (or the file changed since)."""
    kept = json.loads(asset.spec_json or "{}").get(KEY)
    return kept if kept and kept.get("sha") == asset.sha256 and "female_faces" in kept else None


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
    with track_run(db, case.id, "Short picture face check", input_summary=asset.asset_code) as run:
        data, res = await asyncio.wait_for(run_agent("shorts.face_check", get_generation_provider(), json.dumps(payload, ensure_ascii=False), images=[image]),
                                           ai_config.mvp().call_timeout_s)
        stamp_run(run, res, ai_config.agents["shorts.face_check"].role)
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

