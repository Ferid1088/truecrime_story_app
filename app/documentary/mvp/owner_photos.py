"""Photos the owner supplies: they are approved at once and stay approved. The picture describer says which persons of the case
each one shows; the photo is then approved for every requirement of those persons (or, when it shows none, of the places and things
it matches best). The approval is an owner decision, so no later verification round and no re-run of the planner changes it; only the
owner can reject the photo again."""

from __future__ import annotations

import json
import logging

from sqlalchemy.orm import Session

from app.db.models import Case, MvpCandidate, MvpRequirement, VisualAsset, VisualPlan
from app.documentary.mvp import describe as DS
from app.documentary.mvp import verify as VF
from app.documentary.mvp.direct import plain_key
from app.documentary.mvp.library import relevance

log = logging.getLogger(__name__)
UPLOAD = "owner_upload"          # `VisualAsset.found_during` of a photo the owner supplied
BEST_MATCHES = 3                 # requirements a photo that shows no person is approved for


def owner_photos(db: Session, case_id: int) -> list[VisualAsset]:
    return (db.query(VisualAsset).filter(VisualAsset.case_id == case_id, VisualAsset.found_during == UPLOAD,
                                         VisualAsset.asset_type == "photo", VisualAsset.file_removed_at.is_(None))
            .order_by(VisualAsset.id).all())


def approve(db: Session, cand: MvpCandidate) -> None:
    """The owner's approval of this candidate (the same entry the review's Approve button writes)."""
    from app.documentary.mvp.api import apply_decision

    if cand.final_status != "approved":
        apply_decision(db, cand, "approve", "photo supplied by the owner")


def named_by_owner(asset: VisualAsset) -> list[str]:
    """The persons the owner said the photo shows (the describer cannot name a person from a face, so the owner does)."""
    return list(json.loads(asset.spec_json or "{}").get("owner_people") or [])


def shown_persons(asset: VisualAsset) -> set[str]:
    """Who the photo shows: what the owner said, else what the picture's card names from caption and context."""
    return {plain_key(k) for k in (named_by_owner(asset) or DS.people_of(asset))}


def set_people(asset: VisualAsset, keys: list[str]) -> None:
    spec = json.loads(asset.spec_json or "{}")
    spec["owner_people"] = [plain_key(k) for k in keys]
    asset.spec_json = json.dumps(spec, ensure_ascii=False)


def persons_of_case(entities: list[dict]) -> list[dict]:
    return [{"key": plain_key(e["key"]), "name": e.get("name") or e["key"]} for e in entities
            if e.get("key") and e.get("type") == "person"]


def requirements_for(asset: VisualAsset, requirements: list[MvpRequirement], entities: dict[str, dict]) -> list[MvpRequirement]:
    """The requirements the photo is approved for: those of the persons it shows, else of the best matching entities."""
    shown = shown_persons(asset)
    hit = [r for r in requirements if plain_key(r.entity_key) in shown]
    if hit:
        return hit
    ranked = sorted(((relevance(asset, entities[r.entity_key]), r) for r in requirements if r.entity_key in entities),
                    key=lambda x: -x[0])
    return [r for score, r in ranked if score >= 1.0][:BEST_MATCHES]


async def attach(db: Session, case: Case, plan: VisualPlan, entities: list[dict]) -> dict:
    """Describe the owner's photos that have no card yet and approve each for the plan's requirements it belongs to. A photo the owner
    rejected is left alone. Called when the owner uploads and again whenever the planner builds its candidates."""
    requirements = db.query(MvpRequirement).filter(MvpRequirement.visual_plan_id == plan.id).all()
    by_key = {e["key"]: e for e in entities if e.get("key")}
    out = {"photos": 0, "approved_for": 0, "without_requirement": []}
    for asset in owner_photos(db, case.id):
        if DS.card_of(asset) is None:
            await DS.describe_asset(db, case, asset, entities)
        out["photos"] += 1
        chosen = requirements_for(asset, requirements, by_key)
        if not chosen:
            out["without_requirement"].append(asset.asset_code)
            continue
        for req in chosen:
            cand = (db.query(MvpCandidate).filter_by(requirement_id=req.id, visual_asset_id=asset.id).first()
                    or MvpCandidate(requirement_id=req.id, visual_asset_id=asset.id))
            if cand.id is None:
                db.add(cand)
                db.flush()
            if VF.owner_settled(cand) == "rejected":
                continue
            approve(db, cand)
            out["approved_for"] += 1
    db.commit()
    VF.sync_asset_status(db, case.id)
    return out


def people_shown(asset: VisualAsset, entities: list[dict]) -> list[str]:
    """The names of the case's persons the picture's card says it shows."""
    names = {plain_key(e["key"]): e.get("name") or e["key"] for e in entities if e.get("key")}
    return [names[k] for k in sorted(shown_persons(asset)) if k in names]


def summary(db: Session, case: Case, asset: VisualAsset, entities: list[dict]) -> dict:
    """What the upload answer tells the owner about the photo."""
    approved = (db.query(MvpCandidate).filter_by(visual_asset_id=asset.id, final_status="approved").count())
    return {"people": people_shown(asset, entities), "approved_for": approved,
            "card": json.loads(asset.spec_json or "{}").get("picture_card", {}).get("shows")}
