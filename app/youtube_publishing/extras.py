"""What a published YouTube video still needs from YouTube Studio: a full film its end screen, a Short its related video (the full film). Both are done at once when a video becomes public (end_screens,
related_video); this module also finds, for every other way a video can become public (an upload synced later, a click of the owner, a failed try), what is missing, and makes it. The Publishing
status shows a published video with something missing as pink."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import timedelta

from sqlalchemy.orm import Session

from app.db.models import PolicyEvent, Publication
from app.utils import utc_now
from app.youtube_publishing.config import youtube_config

log = logging.getLogger(__name__)
DONE = {"film": "youtube_end_screen", "short": "youtube_related_video"}
FAILED = {"film": "youtube_end_screen_failed", "short": "youtube_related_video_failed"}
NEEDS = {"film": "end screen", "short": "related video"}


def _published(db: Session, case_id: int | None = None) -> list[Publication]:
    query = db.query(Publication).filter(Publication.platform == "youtube", Publication.status == "published", Publication.remote_id.isnot(None), Publication.kind.in_(tuple(DONE)),
                                         Publication.published_at >= youtube_config().end_screen.extras.since)
    return query.filter(Publication.case_id == case_id).all() if case_id is not None else query.all()


def _events(db: Session, case_ids: set[int]) -> dict[int, dict[str, PolicyEvent]]:
    """The latest success and failure event of each publication: {publication id: {decision: event}}."""
    decisions = [*DONE.values(), *FAILED.values()]
    rows = db.query(PolicyEvent).filter(PolicyEvent.case_id.in_(case_ids), PolicyEvent.policy == "publication", PolicyEvent.decision.in_(decisions)).order_by(PolicyEvent.id).all()
    out: dict[int, dict[str, PolicyEvent]] = {}
    for row in rows:
        out.setdefault(json.loads(row.context_json or "{}").get("publication_id"), {})[row.decision] = row
    return out


def missing_for_case(db: Session, case_id: int) -> dict[int, str]:
    """{publication id: what is missing} for the published YouTube films and Shorts of the case where a check in Studio found it missing or could not make it (a failure event and no success event). A
    video that has not been checked yet is not listed: nothing is known about it."""
    pubs = _published(db, case_id)
    events = _events(db, {case_id}) if pubs else {}
    return {p.id: NEEDS[p.kind] for p in pubs if FAILED[p.kind] in events.get(p.id, {}) and DONE[p.kind] not in events[p.id]}


def unchecked_for_case(db: Session, case_id: int) -> set[int]:
    """The published YouTube films and Shorts of the case that no check in Studio has looked at yet."""
    pubs = _published(db, case_id)
    events = _events(db, {case_id}) if pubs else {}
    return {p.id for p in pubs if not events.get(p.id)}


def next_todo(db: Session) -> Publication | None:
    """The oldest published video that lacks what it needs and was not tried within `retry_minutes` (what a check found missing first, then a film before a Short: its Short points to it)."""
    cfg = youtube_config().end_screen.extras
    pubs = _published(db)
    if not pubs:
        return None
    events = _events(db, {p.case_id for p in pubs})
    now, wait = utc_now(), timedelta(minutes=cfg.retry_minutes)
    todo = []
    for p in pubs:
        seen = events.get(p.id, {})
        failed = seen.get(FAILED[p.kind])
        if DONE[p.kind] in seen or (failed is not None and failed.created_at is not None and now - failed.created_at < wait):
            continue
        todo.append(p)
    todo.sort(key=lambda p: (FAILED[p.kind] not in events.get(p.id, {}), p.kind != "film", p.published_at, p.id))          # what a check found missing comes first (it shows pink)
    return todo[0] if todo else None


async def run_pending(db: Session) -> list[int]:
    """Check, and make what is missing for, a few videos (`per_poll`; called at every poll of the automatic publisher). Returns the publications handled. The browser driver is synchronous: it runs in a thread."""
    from app.youtube_publishing import end_screens, related_video

    if not youtube_config().end_screen.extras.enabled:
        return []
    handled = []
    for _ in range(youtube_config().end_screen.extras.per_poll):
        pub = next_todo(db)
        if pub is None:
            break
        work = end_screens.apply_after_public if pub.kind == "film" else related_video.apply_after_public
        pub_id = pub.id
        db.rollback()
        result = await asyncio.to_thread(work, pub_id)
        log.info("studio extras of publication %s: %s", pub_id, result)
        handled.append(pub_id)
        db.expire_all()
    return handled
