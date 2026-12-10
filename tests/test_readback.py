"""A video read back from YouTube right after a write may still be stale; the read is repeated, and a difference that stays is reported."""

import asyncio

from app.youtube_publishing import readback as RB


def _run(reads, expected, attempts=4):
    served, booked = list(reads), []

    async def read():
        return {"tags": served.pop(0) if len(served) > 1 else served[0]}

    async def check(video):
        return {"tags": video["tags"] == expected}

    result = asyncio.run(RB.settled(read, check, attempts=attempts, pause=0, on_read=lambda: booked.append(1)))
    return result, booked


def test_a_stale_first_read_is_repeated_and_the_second_read_settles_it():
    (video, matches, reads), booked = _run([["old"], ["new"]], ["new"])
    assert matches == {"tags": True} and reads == 2 and len(booked) == 2 and video == {"tags": ["new"]}


def test_a_difference_that_stays_after_every_read_is_reported_as_false():
    (_, matches, reads), booked = _run([["old"]], ["new"], attempts=3)
    assert matches == {"tags": False} and reads == 3 and len(booked) == 3


def test_a_correct_first_read_is_not_repeated():
    (_, matches, reads), _ = _run([["new"]], ["new"])
    assert matches == {"tags": True} and reads == 1
