"""Putting the planned call-to-actions into the narration timeline and the picture timeline.

A spoken call-to-action is a block of its own on the line between two beats: every later moment of the narration moves back by its length,
so nothing is cut or overlapped. A picture-only reminder adds no time; it is a window over the running pictures. The picture plan reads the
shifted times, and the pictures that run under a call-to-action are the pictures of the beat before it, continued (no new shot is cut).
"""

from __future__ import annotations

from dataclasses import dataclass

from app.engagement.planner import Moment


@dataclass
class Placed:
    slot: str
    kind: str
    wording_id: str | None
    start: float
    end: float
    audio_seconds: float


@dataclass
class Placement:
    blocks: list[dict]
    items: list[Placed]
    film_seconds: float


def _beat_of(block: dict) -> str:
    return str(block.get("section_id") or "").split(".")[0]


def place(blocks: list[dict], moments: list[Moment], audio_seconds: dict[str, float], wording_ids: dict[str, str],
          film_seconds: float, min_window_seconds: float) -> Placement:
    """`blocks`: the narration blocks in order (block_id, section_id, start, end). `audio_seconds`: the length of the spoken call-to-action of
    each spoken or closing slot (with its silences); `wording_ids`: which wording each of them says."""
    pending = sorted((m for m in moments if m.kind == "spoken"), key=lambda m: m.time)
    shifted, items, inserted = [], [], []          # inserted: (the time in the old narration, seconds put in there)
    grown = 0.0
    for i, block in enumerate(blocks):
        moved = dict(block, start=round(block["start"] + grown, 3), end=round(block["end"] + grown, 3))
        shifted.append(moved)
        ends_beat = i + 1 == len(blocks) or _beat_of(blocks[i + 1]) != _beat_of(block)
        while pending and ends_beat and pending[0].after_beat == _beat_of(block):
            m = pending.pop(0)
            seconds, start = audio_seconds[m.slot], moved["end"]
            items.append(Placed(m.slot, "spoken", wording_ids[m.slot], round(start, 3), round(start + max(seconds, min_window_seconds), 3), seconds))
            inserted.append((block["end"], seconds))
            grown += seconds
    if pending:
        raise ValueError(f"no narration block ends beat {pending[0].after_beat}")

    def shift(t: float) -> float:
        return t + sum(seconds for old, seconds in inserted if old <= t)

    for m in moments:
        if m.kind == "visual":
            start = shift(m.time)
            items.append(Placed(m.slot, "visual", None, round(start, 3), round(start + m.seconds, 3), 0.0))
    total = film_seconds + grown
    for m in moments:
        if m.kind == "closing":
            seconds = audio_seconds[m.slot]
            items.append(Placed(m.slot, "closing", wording_ids[m.slot], round(total, 3), round(total + max(seconds, m.seconds), 3), seconds))
            total += seconds
    return Placement(shifted, sorted(items, key=lambda p: p.start), round(total, 3))
