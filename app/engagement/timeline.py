"""Putting the planned call-to-actions into the narration timeline and the picture timeline.

The spoken call-to-action is a block of its own on the line between two beats: every later moment of the narration moves back by its length,
so nothing is cut or overlapped. The picture plan reads the shifted times, and the pictures that run under it are the pictures of the beat
before it, continued (no new shot is cut).
"""

from __future__ import annotations

from dataclasses import dataclass

from app.engagement.planner import Moment


@dataclass
class Placed:
    wording_id: str
    start: float
    end: float                 # end of the animation window
    audio_seconds: float


@dataclass
class Placement:
    blocks: list[dict]
    item: Placed | None
    film_seconds: float


def beat_of(block: dict) -> str:
    return str(block.get("section_id") or "").split(".")[0]


def place(blocks: list[dict], moment: Moment | None, audio_seconds: float, wording_id: str, min_window_seconds: float) -> Placement:
    """`blocks`: the narration blocks in order (block_id, section_id, start, end). The spoken call-to-action, `audio_seconds` long (with its
    silences), is put after the last block of the moment's beat; every later block moves back by its length."""
    if moment is None:
        return Placement([dict(b) for b in blocks], None, blocks[-1]["end"])
    shifted, item = [], None
    for i, block in enumerate(blocks):
        shift = audio_seconds if item else 0.0
        shifted.append(dict(block, start=round(block["start"] + shift, 3), end=round(block["end"] + shift, 3)))
        if item is None and beat_of(block) == moment.after_beat and (i + 1 == len(blocks) or beat_of(blocks[i + 1]) != moment.after_beat):
            start = shifted[-1]["end"]
            item = Placed(wording_id, round(start, 3), round(start + max(audio_seconds, min_window_seconds), 3), audio_seconds)
    if item is None:
        raise ValueError(f"no narration block ends beat {moment.after_beat}")
    return Placement(shifted, item, round(blocks[-1]["end"] + audio_seconds, 3))
