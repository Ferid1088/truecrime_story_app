"""The owner's own publish click: one film or Short on one platform, now. It is the same publisher as the automatic one (same checks: the Emergency Stop, the approval, the media rules, film first, one
upload per file), started on the owner's click instead of the planned time. What happens is written as events, so the Studio's buttons and lamps can show it: started, done, or failed with the reason."""

from __future__ import annotations

import json
import logging

from sqlalchemy.orm import Session

from app.db.base import SessionLocal
from app.db.models import Publication
from app.publishing import automatic
from app.publishing.registry import PublicationRegistry, PublishingRefused

log = logging.getLogger(__name__)
STARTED, DONE, FAILED = "manual_publish_started", "manual_publish_done", "manual_publish_failed"
EVENTS = (STARTED, DONE, FAILED)
RUNNING_STATUSES = ("uploading", "processing", "publishing")


def current(db: Session, case_id: int, language: str, platform: str, kind: str, asset_key: str) -> Publication | None:
    """The newest publication of that film or Short on that platform that was not voided."""
    return (db.query(Publication).filter(Publication.case_id == case_id, Publication.language == language, Publication.platform == platform, Publication.kind == kind,
                                         Publication.asset_key == asset_key, Publication.status != "voided").order_by(Publication.revision.desc(), Publication.id.desc()).first())


def last_events(db: Session, case_id: int) -> dict[int, tuple[str, str]]:
    """For each publication of the case, its latest manual event: (decision, reason)."""
    from app.db.models import PolicyEvent

    out: dict[int, tuple[str, str]] = {}
    rows = db.query(PolicyEvent).filter(PolicyEvent.case_id == case_id, PolicyEvent.policy == "publication", PolicyEvent.decision.in_(EVENTS)).order_by(PolicyEvent.id).all()
    for row in rows:
        out[json.loads(row.context_json or "{}").get("publication_id")] = (row.decision, row.reason or "")
    return out


def prepare(db: Session, case_id: int, language: str, platform: str, kind: str, asset_key: str) -> Publication:
    """Everything that can be checked before the call to the platform: the publication exists (the plan is made when it does not), is not published or running, and has its approval (given by
    the app's rule when nothing blocks it). Raises PublishingRefused with the reasons."""
    registry = PublicationRegistry(db)
    if registry.cfg.destination(platform, kind) is None or platform not in automatic.PUBLISHERS:
        raise PublishingRefused(f"A {kind} cannot be published to {platform} from here.")
    if registry._stopped():
        raise PublishingRefused("The Emergency Stop is active: nothing is published.")
    pub = current(db, case_id, language, platform, kind, asset_key)
    if pub is None:
        registry.plan(case_id, language)
        pub = current(db, case_id, language, platform, kind, asset_key)
    if pub is None:
        raise PublishingRefused(f"There is no {kind} {asset_key} of this language to publish to {platform}.")
    if pub.status == "published":
        raise PublishingRefused("It is already published here.")
    started = last_events(db, case_id).get(pub.id, ("", ""))[0] == STARTED
    if pub.status in RUNNING_STATUSES or (started and pub.status in automatic.WAITING):
        raise PublishingRefused("It is being published right now.")
    if pub.status == "publish_uncertain":
        raise PublishingRefused("The platform may already have it (the answer was uncertain): check the platform before publishing again.")
    if pub.status in ("failed", "expired") and not pub.remote_id:
        pub.status = "draft"
        db.commit()
    registry.ensure_approved(pub, "owner")
    db.commit()
    return pub


def _refusal_text(exc: Exception) -> str:
    reason = getattr(exc, "reason", "")
    return f"{reason}: {exc}" if reason else f"{type(exc).__name__}: {exc}"


async def run(publication_id: int) -> None:
    """The background part: publish, and write how it ended. It never raises."""
    with SessionLocal() as db:
        pub = db.get(Publication, publication_id)
        registry = PublicationRegistry(db)
        registry.event(pub, STARTED, "", "owner")
        db.commit()
        try:
            await automatic.PUBLISHERS[pub.platform](db, pub, None)()
            db.refresh(pub)
            if pub.status == "published":
                registry.event(pub, DONE, "", "owner")
            else:
                registry.event(pub, FAILED, pub.error or f"it ended as {pub.status}", "owner")
        except Exception as exc:  # noqa: BLE001 - the owner is told why, whatever it was
            db.rollback()
            pub = db.get(Publication, publication_id)
            log.warning("manual publishing of %s failed: %s", publication_id, exc)
            registry.event(pub, FAILED, _refusal_text(exc)[:500], "owner")
        db.commit()


def refused(db: Session, case_id: int, language: str, platform: str, kind: str, asset_key: str, exc: PublishingRefused) -> None:
    """Keep the reason of a refusal where the Studio shows it (next to the button)."""
    pub = current(db, case_id, language, platform, kind, asset_key)
    if pub is not None:
        PublicationRegistry(db).event(pub, FAILED, "; ".join(exc.reasons) if exc.reasons else str(exc), "owner")
        db.commit()

