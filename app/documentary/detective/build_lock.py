"""One builder at a time for the reveal graph of a blueprint.

The graph, its narration units and its cards belong to the blueprint, not to a language: every language's film job runs the toolkit stage on the same graph. Two builders at once would insert the same
scenes (unique key graph + scene key) or make two graphs. The first one builds; the others wait here and then find the finished cards, which stay (`toolkit.invoke` goes on where a run stopped).

On PostgreSQL the lock is a session advisory lock on a connection of its own (it works across the API, worker and job processes); polled, so the event loop is never blocked. Any other database (the unit-test
SQLite) is single-process, and an asyncio lock per blueprint does the same there.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.ai_config import ai_config

_NAMESPACE = 0x44425447             # "DBTG": the advisory-lock key space of the detective graph builders
_local: dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)


@asynccontextmanager
async def graph_build_lock(db: Session, blueprint_id: int):
    """Hold the builder's lock of a blueprint's graph; the session's loaded rows are refreshed once it is acquired, because another builder has written meanwhile."""
    engine = db.get_bind()
    if engine.dialect.name != "postgresql":
        async with _local[blueprint_id]:
            db.expire_all()
            yield
        return
    poll = ai_config.detective_toolkit.build_lock_poll_seconds
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as lock:
        while not lock.execute(text("SELECT pg_try_advisory_lock(:ns, :key)"), {"ns": _NAMESPACE, "key": blueprint_id}).scalar():
            await asyncio.sleep(poll)
        try:
            db.rollback()
            yield
        finally:
            lock.execute(text("SELECT pg_advisory_unlock(:ns, :key)"), {"ns": _NAMESPACE, "key": blueprint_id})
