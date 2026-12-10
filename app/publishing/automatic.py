"""The automatic publisher: a publication of the owner's approved plan whose planned time has come is published by the application, when the owner has switched it on (config/publishing.json:
automatic_publishing.enabled; on since the owner said go on 2026-11-22). It is the same publisher as the owner's click, with the same checks (the Emergency Stop, the owner's approval, the
media rules, the file hashed afresh, one upload per file) and nothing more: it never retries a failed publication (`automatic_retries` is 0), never publishes a draft, publishes what the plan left
overdue at the next poll (`publish_overdue`; otherwise nothing outside its window), and only publishes where a publisher is built (Facebook, YouTube, Instagram; TikTok has none). Everything else is left for the owner, whom Monitoring tells."""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy.orm import Session

from app.core.env import env_value
from app.db.base import SessionLocal
from app.db.models import Publication
from app.publishing.config import publishing_config
from app.publishing.registry import PublicationRegistry
from app.utils import utc_now

log = logging.getLogger(__name__)
WAITING = ("publication_approved", "scheduled", "ready")      # what the owner approved in the plan: a draft is never published; "ready" is an upload that waits, private, for its time
_task: asyncio.Task | None = None
_reported: set[tuple[int, str]] = set()          # (publication, reason) already recorded: a refusal is written once, not at every poll


AUTOMATIC_PLATFORMS = ("facebook", "youtube", "instagram")      # where a publisher is built (TikTok has none: it stays with the owner)


def due(db: Session, registry: PublicationRegistry | None = None) -> list[Publication]:
    """The publications of the owner's approved plan whose time has come and whose window is still open, in the order of their times (a read: nothing is changed)."""
    now = utc_now()
    query = db.query(Publication).filter(Publication.platform.in_(AUTOMATIC_PLATFORMS), Publication.status.in_(WAITING), Publication.scheduled_at.isnot(None), Publication.scheduled_at <= now)
    if not publishing_config().automatic_publishing.publish_overdue:
        query = query.filter(Publication.window_ends_at.isnot(None), Publication.window_ends_at >= now)
    found = query.order_by(Publication.scheduled_at, Publication.id).all()
    registry = registry or PublicationRegistry(db)
    return [p for p in found if registry.cfg.language_enabled(p.language) and (d := registry.cfg.destination(p.platform, p.kind)) is not None and d.automation_allowed]


def _facebook(db: Session, pub: Publication, factory):
    from app.meta_publishing.facebook_publisher import FacebookPublisher, Mode

    async def run():
        await (factory or FacebookPublisher)(db, language=pub.language).run(pub.id, Mode.PUBLISH, None)

    return run


def _youtube(db: Session, pub: Publication, factory):
    from app.youtube_publishing.uploader import YouTubeUploader

    async def run():
        uploader = (factory or YouTubeUploader.for_publication)(db, pub.id)
        if pub.status == "ready":                                            # uploaded and processed, private: it goes public now
            await uploader.publish_ready(pub.id)
        else:
            await uploader.run(pub.id, None, automatic=True)

    return run


def _instagram(db: Session, pub: Publication, factory):
    from app.meta_publishing.config import meta_config
    from app.meta_publishing.publisher import InstagramReelsPublisher, Mode

    async def run():
        publisher = (factory or (lambda language: InstagramReelsPublisher(meta_config().instagram.for_language(language))))(pub.language)
        kwargs = dict(language=pub.language, clip_key=pub.asset_key, case_id=pub.case_id, automatic=True)
        if not (pub.status == "ready" and pub.container_id):                # the Reel is prepared first (container, upload, processing), then published
            await publisher.run(db, mode=Mode.UPLOAD_ONLY, **kwargs)
            db.refresh(pub)
        if pub.status == "ready" and pub.container_id:
            await publisher.run(db, mode=Mode.PUBLISH, **kwargs)

    return run


PUBLISHERS = {"facebook": _facebook, "youtube": _youtube, "instagram": _instagram}


def _refusals() -> tuple[type[Exception], ...]:
    from app.meta_publishing.facebook_publisher import Refused as FacebookRefused
    from app.meta_publishing.publisher import Refused as InstagramRefused
    from app.youtube_publishing.uploader import Refused as YouTubeRefused

    return FacebookRefused, InstagramRefused, YouTubeRefused


async def publish_due(db: Session, *, publisher_factories: dict | None = None) -> list[int]:
    """Publish what is due, one publication after the other. Returns the ids that were started. Does nothing while the master switch is off or the Emergency Stop is active."""
    if not publishing_config().automatic_publishing.enabled:
        return []
    registry = PublicationRegistry(db)
    if registry._stopped():
        return []
    registry.retire_switched_off_languages()
    for case_id in {c for (c,) in db.query(Publication.case_id).filter(Publication.status.in_(("draft",) + WAITING)).distinct()}:
        registry._approve_covers_by_rule(case_id)          # no cover waits for the owner: the app approves a clean one by its own rule as soon as it exists
    factories = publisher_factories or {}
    started = []
    for pub in due(db, registry):
        try:
            await PUBLISHERS[pub.platform](db, pub, factories.get(pub.platform))()
        except ValueError as exc:                                                    # a language with no account of its own: nothing is published for it
            if (pub.id, "no_page") not in _reported:
                _reported.add((pub.id, "no_page"))
                registry.event(pub, "automatic_blocked", f"no_page: {exc}", "automatic")
                db.commit()
            continue
        except _refusals() as exc:
            if (pub.id, exc.reason) not in _reported:
                _reported.add((pub.id, exc.reason))
                log.warning("automatic publishing of %s was refused: %s (%s)", pub.id, exc, exc.reason)
                registry.event(pub, "automatic_blocked", f"{exc.reason}: {exc}", "automatic")
                db.commit()
            continue
        started.append(pub.id)
    return started


async def _loop() -> None:
    while True:
        try:
            with SessionLocal() as db:
                done = await publish_due(db)
                from app.youtube_publishing import extras

                await extras.run_pending(db)                     # what a published YouTube video still needs from Studio (end screen, related video), however it became public
            if done:
                log.info("automatic publishing handled publications %s", done)
        except Exception as exc:  # noqa: BLE001 - the automatic publisher never dies
            log.warning("automatic publishing tick failed: %s", exc)
        await asyncio.sleep(publishing_config().automatic_publishing.poll_seconds)


def disabled() -> bool:
    return (env_value("TRUECRIME_DISABLE_SCHEDULER", "") or "").lower() in ("1", "true", "yes") or not publishing_config().automatic_publishing.enabled


def start() -> bool:
    global _task
    if disabled() or (_task is not None and not _task.done()):
        return False
    _task = asyncio.get_event_loop().create_task(_loop())
    return True


def stop() -> None:
    global _task
    if _task is not None:
        _task.cancel()
        _task = None
