"""The pictures of a Short: the photographs the owner approved for the case's film (the approved package of the English picture plan), each with at least one woman's face in it (other faces may be
there too). The face is found by the vision check of the face rule (`shortform/face_check`), kept per photograph file, so a photograph is looked at once for all Shorts and languages. A picture that
shows custody or court (it would spoil the outcome), is not cleared for the film, is a document or a collage, or is too small is never used; a photograph another Short of the language shows is used last."""

from __future__ import annotations

from collections import Counter

from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.db.models import Case, MvpCandidate, MvpRequirement, VisualAsset
from app.documentary import storage
from app.documentary.mvp import reference as REF
from app.documentary.visuals import rights as R
from app.documentary.visuals.spoilers import shows_custody
from app.shortform import face_check as FR


class NoWomenPictures(RuntimeError):
    pass


def approved(db: Session, case_id: int) -> list[VisualAsset]:
    """The approved photographs of the case that a Short may show, in the order of their ids."""
    plan = REF.english_needs_plan(db, case_id)
    if plan is None:
        raise NoWomenPictures(f"case {case_id} has no approved pictures yet (no English picture plan)")
    cfg = ai_config.short_form.voiced
    rows = (db.query(VisualAsset).join(MvpCandidate, MvpCandidate.visual_asset_id == VisualAsset.id).join(MvpRequirement, MvpRequirement.id == MvpCandidate.requirement_id)
            .filter(MvpRequirement.visual_plan_id == plan.id, MvpCandidate.final_status == "approved", VisualAsset.asset_type == "photo", VisualAsset.file_removed_at.is_(None))
            .order_by(VisualAsset.id).all())
    out, seen = [], set()
    for asset in rows:
        if asset.id in seen:
            continue
        seen.add(asset.id)
        path = storage.resolve(asset.local_path) if asset.local_path else None
        if (path is None or not path.is_file() or not R.usable(asset) or shows_custody(asset) or (asset.subject_type or "") in cfg.picture_skip_kinds
                or (asset.width or 0) < cfg.picture_min_px[0] or (asset.height or 0) < cfg.picture_min_px[1]):
            continue
        out.append(asset)
    return out


def _entry(asset: VisualAsset, verdict: dict) -> dict:
    return {"asset_id": asset.id, "code": asset.asset_code, "path": str(storage.resolve(asset.local_path)), "faces": verdict["faces"], "female_faces": verdict["female_faces"], "box": verdict.get("box")}


async def with_women(db: Session, case: Case, count: int, used: Counter | None = None, minimum: int | None = None) -> list[dict]:
    """`count` approved photographs with a woman's face, the ones the language's other Shorts show least first (those where one woman's face is located first: the picture is cut around it).
    Photographs without a kept verdict are checked, at most `face_checks_max` of them; fewer than `minimum` (default `count`) found is an error, never a picture without a woman (unless the owner allowed other photographs for the case); between the two, each picture stays on screen a little longer."""
    minimum = count if minimum is None else minimum
    used = used or Counter()
    pool = sorted(approved(db, case.id), key=lambda a: (used[a.id], a.id))
    good: list[dict] = []
    for asset in pool:
        if (kept := FR.verdict(asset)) is not None and kept["female_faces"] >= 1:
            good.append(_entry(asset, kept))
    unchecked = [a for a in pool if FR.verdict(a) is None][:ai_config.short_form.voiced.face_checks_max]
    for asset in unchecked:
        if len([g for g in good if g["box"]]) >= count:
            break
        if (verdict := await FR.inspect(db, case, asset))["female_faces"] >= 1:       # one at a time: the checks share the session
            good.append(_entry(asset, verdict))
    good.sort(key=lambda g: (used[g["asset_id"]], not g["box"], g["asset_id"]))
    if len(good) < minimum and case.id in ai_config.short_form.voiced.other_photo_case_ids:
        taken = {g["asset_id"] for g in good}
        good += [_entry(a, FR.verdict(a) or {"faces": 0, "female_faces": 0}) for a in pool if a.id not in taken][:count - len(good)]       # the owner allows other photographs for this case: after the ones with a woman
    if len(good) < minimum:
        raise NoWomenPictures(f"only {len(good)} approved photographs with a woman's face were found for case {case.id}; {minimum} are needed")
    return good[:count]
