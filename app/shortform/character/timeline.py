"""The speaker-tagged timeline of a documentary: every turn of the central narrator and of the first-person characters with its words, its voice and its time on the clock of the finished mix.

A production film that is told by one narrator carries none of this; the multi-perspective story mode (app/audiodrama, owner spec docs/audiodrama_panel/multiperspective_spec.md) does. `from_drama` reads that
mode's own files (the performed screenplay, the mix report with the real placement times of the takes, the cast plan); `load` / `save` are the contract a production film would write."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from app.shortform.character.settings import settings

_HESITATION = re.compile(r"…|\.\.\.|<breath|\b(er|um|uh)\b", re.IGNORECASE)


@dataclass
class Turn:
    id: str
    speaker: str
    kind: str                              # "narrator" | "character"
    voice: str
    text: str
    start: float                           # seconds on the mix's clock
    end: float
    tone: str = ""
    source_type: str = "narration"         # narration | performed_reading | authentic_recording
    scene: str = ""
    hesitations: int = 0

    @property
    def seconds(self) -> float:
        return self.end - self.start


@dataclass
class Role:
    role: str
    voice: str
    kind: str
    tokens: list[str] = field(default_factory=list)       # the words by which the narrator introduces the role


@dataclass
class SpeakerTimeline:
    language: str
    mix: str
    turns: list[Turn]
    cast: list[Role]
    open_findings: list[str] = field(default_factory=list)       # turn ids with a finding the story's own inspection left open
    visual_timeline: bool = False                                  # whether the film's own visual plan (boards, portraits, reveals) is attached to this timeline

    def turn(self, turn_id: str) -> Turn:
        return next(t for t in self.turns if t.id == turn_id)

    def role(self, speaker: str) -> Role | None:
        return next((r for r in self.cast if r.role == speaker), None)

    def has_speakers(self) -> bool:
        return any(t.kind == "character" for t in self.turns) and any(t.kind == "narrator" for t in self.turns)

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=1), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> SpeakerTimeline:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls(raw["language"], raw["mix"], [Turn(**t) for t in raw["turns"]], [Role(**r) for r in raw["cast"]], raw.get("open_findings", []), raw.get("visual_timeline", False))


def from_drama(script, report: dict, durations: dict[str, float], cast_plan: dict, mix: str, language: str, open_findings: list[str] | None = None) -> SpeakerTimeline:
    """The timeline of a finished drama: `script` is the parsed screenplay, `report` the mix report (its `placements` hold each take's real start and end), `durations` the length of each take in
    seconds (the first line is not in the placements as an entering line, so its end is the next placement's `holder_end`), `cast_plan` the plan's roles with their introductions."""
    places = {p["line_id"]: p for p in report["placements"]}
    lines = [(scene, item) for scene in script.scenes for item in scene.items if hasattr(item, "speaker")]
    turns: list[Turn] = []
    for position, (scene, line) in enumerate(lines):
        if line.id in places:
            start, end = places[line.id]["speech_at"], places[line.id]["entering_end"]
        else:
            following = places[lines[position + 1][1].id]
            end = following["holder_end"]
            start = end - durations[line.id]
        character = script.characters[line.speaker]
        narrator = character.is_narrator
        turns.append(Turn(line.id, line.speaker, "narrator" if narrator else "character", character.voice_name, line.text, round(start, 3), round(end, 3), line.tone,
                          "narration" if narrator else "performed_reading", scene.id, len(_HESITATION.findall(line.performance_text))))
    cast = [Role(settings().narrator_key, next(c.voice_name for c in script.characters.values() if c.is_narrator), "narrator")]
    for entry in cast_plan.get("roles", []):
        tokens = [t.lower() for t in entry.get("introduction", {}).get("tokens", [])] + [entry["role"].lower()]
        cast.append(Role(entry["role"], script.characters[entry["role"]].voice_name if entry["role"] in script.characters else "", "character", sorted(set(tokens))))
    return SpeakerTimeline(language, mix, turns, cast, open_findings or [])
