"""Everything that can be in a film, as the owner reviews it: every approved picture, every approved video and moment clip (with the video it was cut from, its source link, the story
moment it is for, its rights and whether it is provably about the case), and, in a group of their own, the pictures the app itself made (labelled reconstructions). Items added
after the owner's approval are marked, and a finished film's shots are checked against this list: a shot whose picture is not on it is reported."""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.db.models import (
    EditorialBlueprint,
    MvpCandidate,
    MvpRequirement,
    ProductionScript,
    VisualAsset,
    VisualPlan,
)
from app.documentary.mvp import reference as REF
from app.documentary.mvp import visual_gate as VG
from app.documentary.visual_selection import gates
from app.documentary.visual_selection import labels as LB


def _beat_summaries(db: Session, plan: VisualPlan) -> dict[str, str]:
    blueprint = db.get(EditorialBlueprint, plan.blueprint_id)
    return {b["id"]: (b.get("summary") or "")[:200] for b in json.loads(blueprint.blueprint_json or "{}").get("beats") or []} if blueprint else {}


def _item(db: Session, asset: VisualAsset, moments: list[dict], unseen: set[int], entities: list[dict]) -> dict:
    spec = json.loads(asset.spec_json or "{}")
    meta = spec.get("visual_selection")
    source = gates._source_of(db, asset)
    video = asset.asset_type == "video"
    allowed, why = gates.video_verdict(db, asset, entities) if video and asset.provider != "generated" else (True, "")
    reconstruction = asset.provider == "generated" and bool(meta)
    state, reason = "in the film's pool", ""
    if asset.id in unseen:
        state, reason = "added since your approval: left out until you approve it", "added after the owner's approval"
    elif not allowed:
        state, reason = "refused: not provably about the case", why
    return {
        "asset_id": asset.id, "asset_code": asset.asset_code, "kind": "reconstruction" if reconstruction else ("video" if video else "photo"), "asset_type": asset.asset_type,
        "title": asset.title, "description": asset.description, "provider": asset.provider,
        "source_name": source.source_name, "source_url": source.page_url or source.source_url, "source_title": source.title if source is not asset else None,
        "parent_code": source.asset_code if source is not asset else None,
        "rights": asset.rights_status, "rights_reason": asset.rights_reason, "licence": asset.license, "verification": asset.verification_status,
        "relevance": ({"provably_about_the_case": allowed, "why": why} if video and asset.provider != "generated" else None),
        "clip_start": asset.clip_start, "clip_end": asset.clip_end, "duration_seconds": asset.duration_seconds,
        "moments": moments[:12], "moment_count": len(moments), "unseen": asset.id in unseen, "film_state": state, "film_state_reason": reason,
        "reconstruction": ({"category": meta.get("category"), "transparency_class": meta.get("transparency_class"), "label": LB.label_text(meta.get("label_key"), "en"),
                            "continuity_key": meta.get("continuity_key")} if reconstruction else None),
        "thumb_url": f"/api/visuals/{asset.id}/file?thumb=1", "file_url": f"/api/visuals/{asset.id}/file",
    }


def film_items(db: Session, case_id: int) -> dict:
    plan = REF.english_needs_plan(db, case_id)
    if plan is None:
        return {"state": "none", "photos": [], "videos": [], "reconstructions": [], "unseen": []}
    entities = json.loads(plan.requirements_json or "{}").get("entities") or []
    unseen = {a.id for a in VG.unseen_items(db, case_id)}
    summaries = _beat_summaries(db, plan)
    rows = (db.query(MvpCandidate, MvpRequirement).join(MvpRequirement, MvpRequirement.id == MvpCandidate.requirement_id)
            .filter(MvpRequirement.case_id == case_id, MvpRequirement.visual_plan_id.in_(REF.english_plan_ids(db, case_id)), MvpCandidate.final_status == "approved").all())
    moments: dict[int, list[dict]] = {}
    for cand, req in rows:
        spec = json.loads(req.spec_json or "{}")
        moments.setdefault(cand.visual_asset_id, []).append({
            "beat_id": req.beat_id, "beat": summaries.get(req.beat_id, ""), "requirement": req.requirement_key, "function": req.function,
            "need": spec.get("need") or ("a moment cut for a bare stretch of this beat" if req.function == "moment" else "")})
    assets = (db.query(VisualAsset).filter(VisualAsset.id.in_(list(moments) or [0]), VisualAsset.file_removed_at.is_(None)).order_by(VisualAsset.id).all())
    items = [_item(db, a, moments[a.id], unseen, entities) for a in assets]
    groups = {"photos": [], "videos": [], "reconstructions": []}
    for item in items:
        groups[{"photo": "photos", "video": "videos", "reconstruction": "reconstructions"}[item["kind"]]].append(item)
    return {"state": VG.status(db, case_id)["state"], "photos": groups["photos"], "videos": groups["videos"], "reconstructions": groups["reconstructions"],
            "unseen": [i["asset_code"] for i in items if i["unseen"]], "refused_videos": [i["asset_code"] for i in groups["videos"] if i["film_state"].startswith("refused")]}


def shot_map(db: Session, case_id: int, script_id: int | None = None) -> dict:
    """Every picture, clip and document shot of the film's production script (the newest English one unless one is named) and whether the review shows its item."""
    query = db.query(ProductionScript).filter(ProductionScript.case_id == case_id, ProductionScript.language == REF.draft_language())
    row = db.get(ProductionScript, script_id) if script_id else query.order_by(ProductionScript.id.desc()).first()
    if row is None:
        return {"script_id": None, "shots": 0, "mapped": 0, "unmapped": []}
    listed = film_items(db, case_id)
    visible = {i["asset_code"] for g in ("photos", "videos", "reconstructions") for i in listed[g]}
    assets = {a.asset_code: a for a in db.query(VisualAsset).filter(VisualAsset.case_id == case_id).all()}
    unmapped, total = [], 0
    for shot in json.loads(row.script_json or "{}").get("shots") or []:
        code = shot.get("asset_id")
        if not code or shot.get("kind") not in ("image", "video", "document"):
            continue
        total += 1
        asset = assets.get(code)
        app_graphic = asset is not None and asset.provider == "generated" and not json.loads(asset.spec_json or "{}").get("visual_selection")      # maps and cards: made by the app from case data
        owner_upload = asset is not None and asset.provider in ("upload", "owned")
        if code not in visible and not app_graphic and not owner_upload:
            unmapped.append({"asset": code, "start": round(shot["start"], 1), "kind": shot["kind"], "title": (asset.title if asset else None)})
    return {"script_id": row.id, "shots": total, "mapped": total - len(unmapped), "unmapped": unmapped}
