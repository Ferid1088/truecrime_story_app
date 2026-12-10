"""Reading a changed video back from YouTube: the Data API and the thumbnail CDN answer a little late after a write, so a first read can still show the old tags or thumbnail."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable


async def settled(read: Callable[[], Awaitable[dict]], check: Callable[[dict], Awaitable[dict[str, bool]]], *, attempts: int, pause: float, on_read: Callable[[], None] = lambda: None) -> tuple[dict, dict[str, bool], int]:
    """Read the video and compare it with `check` (a dict name -> bool) until every comparison is true; at most `attempts` reads, `pause` seconds apart. Returns the last video, its comparisons and the number of reads.
    A comparison that is still false after the last read stays false: the caller stops on it."""
    video, matches = {}, {}
    for reads in range(1, attempts + 1):
        video = await read()
        on_read()
        matches = await check(video)
        if all(matches.values()):
            return video, matches, reads
        if reads < attempts:
            await asyncio.sleep(pause)
    return video, matches, attempts
