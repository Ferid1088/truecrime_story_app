"""The case-level visual approval: one owner decision on the shared picture package, required before any language's film is directed or rendered.

The pictures and videos of a case are the English film's (mvp/reference.py): every other language uses what the English plan approved. So the owner reviews that package once.
Automated validation never counts as this approval. The approval names a checksum of the approved items. OWNER RULE (2026-11-27): the owner approves once; a later change (a picture is withdrawn, replaced or added, a new story plan) does not close the gate or ask again, it is only reported as
`changed_since_approval`. But only what the owner SAW may be in a film: the approval records the approved pictures (`asset_ids`); a picture added later waits for his next approval and is left out meanwhile (`unseen_items`). Withdrawing the approval is the owner's own act. The record lives in the English plan's `validation_json` (`mvp.owner_visual_approval`)."""

from __future__ import annotations

import hashlib
import json

from sqlalchemy.orm import Session

from app.db.models import MvpCandidate, MvpRequirement, VisualAsset, VisualPlan
from app.documentary.mvp import reference as REF
from app.documentary.pipeline.errors import AwaitingPictureReview
from app.utils import utc_now

WAITING_MARK = "the case's visual approval"          # in the message of a job that waits here: the autopilot resumes it once the gate is open


class VisualApprovalError(ValueError):
    pass


def package_sha(db: Session, plan: VisualPlan) -> str:
    """A checksum of exactly what the film may show: the approved item of every requirement."""
    rows = (db.query(MvpRequirement.requirement_key, MvpCandidate.visual_asset_id)
            .join(MvpCandidate, MvpCandidate.requirement_id == MvpRequirement.id)
            .filter(MvpRequirement.visual_plan_id == plan.id, MvpCandidate.final_status == "approved").all())
    return hashlib.sha256(json.dumps(sorted((str(k), int(a)) for k, a in rows)).encode()).hexdigest()


def _record(db: Session, case_id: int) -> dict | None:
    """The owner's approval stays with the case: the newest English plan that carries one counts, also after a re-plan made a newer plan."""
    for plan in REF.english_needs_plans(db, case_id):
        record = (json.loads(plan.validation_json or "{}").get("mvp") or {}).get("owner_visual_approval")
        if record:
            return record
    return None


def status(db: Session, case_id: int) -> dict:
    """`none`: there is no English picture plan yet; `awaiting_owner`: not approved; `approved` (once approved it stays approved, `changed_since_approval` tells the package differs from the approved one)."""
    plan = REF.english_needs_plan(db, case_id)
    if plan is None:
        return {"state": "none", "open": False, "reason": "The English picture plan is not made yet."}
    sha, record = package_sha(db, plan), _record(db, case_id)
    if record is None:
        return {"state": "awaiting_owner", "open": False, "plan_id": plan.id, "package_sha256": sha, "reason": "The owner has not approved the case's pictures and videos."}
    unseen = unseen_items(db, case_id)
    return {"state": "approved", "open": True, "plan_id": plan.id, "package_sha256": sha, "approved_at": record.get("approved_at"), "note": record.get("note"),
            "changed_since_approval": record.get("package_sha256") != sha,
            "unseen_items": len(unseen), "unseen_item_codes": sorted(a.asset_code for a in unseen)}


def unseen_items(db: Session, case_id: int) -> list[VisualAsset]:
    """The approved pictures and clips of the current English plan that the owner has not seen (added after his approval): they stay out of every film until he approves again."""
    from app.documentary.visual_selection import gates

    plan, record = REF.english_needs_plan(db, case_id), _record(db, case_id)
    if plan is None or record is None:
        return []
    ids = gates.unseen_asset_ids(db, plan, record)
    return db.query(VisualAsset).filter(VisualAsset.id.in_(ids or [0])).order_by(VisualAsset.id).all()


def allowed_in_film(db: Session, plan: VisualPlan, asset: VisualAsset) -> bool:
    """False for an approved picture the owner never saw (see `unseen_items`)."""
    from app.documentary.visual_selection import gates

    case_plan = REF.english_needs_plan(db, plan.case_id)
    if case_plan is None:
        return True
    return asset.id not in gates.unseen_asset_ids(db, case_plan, _record(db, plan.case_id))


def approve(db: Session, case_id: int, note: str | None = None) -> dict:
    """The owner approves the package as it is now. This is the owner's picture review 1 as well (the English film does not stop for it again)."""
    plan = REF.english_needs_plan(db, case_id)
    if plan is None:
        raise VisualApprovalError("The English picture plan is not made yet: there is nothing to approve.")
    validation = json.loads(plan.validation_json or "{}")
    mvp = validation.setdefault("mvp", {})
    from app.documentary.visual_selection import gates

    mvp["owner_visual_approval"] = {"package_sha256": package_sha(db, plan), "approved_at": utc_now().isoformat(), "note": note,
                                    "asset_ids": sorted(gates.approved_asset_ids(db, plan))}          # exactly the pictures he saw
    mvp["reviews"] = max(int(mvp.get("reviews") or 0), 1)
    plan.validation_json = json.dumps(validation, ensure_ascii=False)
    db.commit()
    return status(db, case_id)


def withdraw(db: Session, case_id: int) -> dict:
    for plan in REF.english_needs_plans(db, case_id):
        validation = json.loads(plan.validation_json or "{}")
        if (validation.get("mvp") or {}).pop("owner_visual_approval", None) is not None:
            plan.validation_json = json.dumps(validation, ensure_ascii=False)
    db.commit()
    return status(db, case_id)


def guard(db: Session, case_id: int, language: str) -> None:
    """Stops the run (resumable) before the film is directed and rendered until the owner has approved the case's picture package."""
    state = status(db, case_id)
    if not state["open"]:
        raise AwaitingPictureReview(f"Awaiting picture review: the {language} film waits for {WAITING_MARK}. {state['reason']} "
                                    "Open Review pictures and approve the package; the film goes on by itself.")
