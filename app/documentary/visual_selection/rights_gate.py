"""The rights gate: an externally sourced image is used only with established usage rights; otherwise the next category applies.
Wraps the existing classifier (`visuals/rights.py`) and keeps the full rights metadata of the spec beside the asset."""

from __future__ import annotations

from app.core.ai_config import ai_config
from app.documentary.visual_selection.settings import settings
from app.documentary.visuals import rights as R

COMMERCIAL = {"owned": True, "licensed": True, "public_domain": True, "creative_commons": "check_licence_terms",
              "editorial_review_required": "not_established", "permission_required": False, "unknown": "not_established", "do_not_use": False}
MODIFY = {"owned": True, "licensed": "per_licence", "public_domain": True, "creative_commons": "check_licence_terms",
          "editorial_review_required": "not_established", "permission_required": False, "unknown": "not_established", "do_not_use": False}


def rights_record(asset) -> dict:
    """source URL, owner, licence, commercial and modification rights, attribution and verification of one asset (nothing is guessed:
    what the library does not hold is 'not_established')."""
    status = asset.rights_status
    return {
        "source_url": asset.source_url or asset.page_url,
        "owner": asset.credit or asset.source_name or "not_established",
        "licence": asset.license or "not_established",
        "rights_status": status,
        "rights_reason": asset.rights_reason,
        "commercial_rights": COMMERCIAL.get(status, "not_established"),
        "modification_rights": MODIFY.get(status, "not_established"),
        "attribution_required": R.needs_attribution(status),
        "editorial_approved": asset.editorial_approved_at is not None,
        "verification_status": asset.verification_status,
        "usable": usable(asset),
    }


def established(asset) -> bool:
    """Usage rights are established: the status is cleared for the strict profile (`rights_profile`, the publish profile: owned, licensed, public domain,
    creative commons), or a person recorded an editorial approval of the picture. Unlike the existing preview rule this does not depend on
    `rights.enforce`: an online picture of unknown or editorial-only status is never assumed to be usable."""
    cleared = ai_config.rights.allowed_for_render.get(settings()["rights_profile"], [])
    return asset.rights_status in cleared or (asset.rights_status == "editorial_review_required" and asset.editorial_approved_at is not None)


def usable(asset) -> bool:
    """A picture goes into a film only when its rights are established and it was verified as the right picture. Anything else falls through to the
    next category of the hierarchy."""
    return established(asset) and asset.verification_status == "verified"


def usable_with_package(asset, package_approved: bool) -> bool:
    """`usable`, or: the owner approved the case's whole picture package (mvp/visual_gate, recorded and unchanged since) and this editorial-review picture
    is verified and part of it. The package approval is the owner's editorial decision for the pictures he released; it never covers permission_required or do_not_use."""
    return usable(asset) or (package_approved and asset.rights_status == "editorial_review_required" and asset.verification_status == "verified")
