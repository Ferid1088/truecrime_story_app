"""The listener of the sound library: the audio listener model hears each made sound, names it, and the sound is kept only if it is what was meant (a spot is one identifiable sound, a bed an even ambience with no
distinct event, a murmur has no intelligible words; none has music or babble). A rejected sound is made again (the next variant of the same prompt) up to the config's attempts, then dropped. Every verdict is kept
beside the sound file, so a sound is never judged twice."""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from app.agents.runner import run_agent
from app.audiodrama.agents import Staged
from app.audiodrama.models import SoundSpec
from app.audiodrama.studio import SoundStudio
from app.core.prompts import prompt, prompt_sha256


@dataclass
class Heard:
    cue_id: str
    kind: str
    variant: int
    heard: str
    speech: str
    music: bool
    identifiable: bool
    distinct_events: bool
    matches: bool
    accepted: bool
    why: str


def judge(kind: str, row: dict) -> tuple[bool, str]:
    """(accepted, the reasons it was not) of one listener answer against what the kind of sound must be."""
    speech, problems = str(row.get("speech", "")), []
    if speech == "intelligible" or (speech == "indistinct" and kind != "murmur"):
        problems.append(f"voices heard ({speech})")
    if row.get("music"):
        problems.append("music heard")
    if not row.get("identifiable"):
        problems.append("not identifiable")
    if not row.get("matches"):
        problems.append("not the intended sound")
    if kind == "bed" and row.get("distinct_events"):
        problems.append("a bed with distinct events")
    return not problems, "; ".join(problems)


class SoundListener(Staged):
    def __init__(self, db=None, case_id: int | None = None, gen=None):
        super().__init__(db, case_id, gen)
        self.listener = self.cfg.sound.listener
        self.calls = 0

    @staticmethod
    def kind_of(spec: SoundSpec) -> str:
        return spec.cue_id.split(":", 1)[0] if spec.cue_id.split(":", 1)[0] in ("spot", "bed", "murmur") else "bed"

    async def hear(self, spec: SoundSpec, raw: Path) -> Heard:
        kind = self.kind_of(spec)
        name = spec.cue_id.split(":", 2)[-1].replace("_", " ")
        body = json.dumps({"kind": kind, "name": name, "intended": spec.prompt}, ensure_ascii=False)
        audio = raw.read_bytes()
        key = hashlib.sha256(audio + body.encode() + prompt_sha256("audiodrama/sound_listener").encode()).hexdigest()
        saved = raw.with_suffix(".heard.json")
        if saved.exists():
            cached = json.loads(saved.read_text(encoding="utf-8"))
            if cached.get("key") == key:
                return Heard(**cached["heard"])
        data = "data:audio/mpeg;base64," + base64.b64encode(audio).decode()
        got, _ = await self._run(f"Drama sound listener {spec.cue_id}", lambda: run_agent("audiodrama_sound_listener", self.gen, body, system=prompt("audiodrama/sound_listener"), images=[data]),
                                 "audiodrama_sound_listener")
        row = got if isinstance(got, dict) else {}
        self.calls += 1
        accepted, why = judge(kind, row)
        heard = Heard(spec.cue_id, kind, spec.variant, str(row.get("heard", "")), str(row.get("speech", "")), bool(row.get("music")), bool(row.get("identifiable")), bool(row.get("distinct_events")),
                      bool(row.get("matches")), accepted, why)
        saved.write_text(json.dumps({"key": key, "heard": asdict(heard)}, ensure_ascii=False), encoding="utf-8")
        return heard


class VerifiedSounds:
    """The studio's sounds with the listener's check: `sound` returns the normalised file of a sound that was heard and accepted, or None when every attempt was rejected; `checks` keeps every verdict."""

    def __init__(self, studio: SoundStudio, listener: SoundListener | None):
        self.studio, self.listener = studio, listener
        self.checks: list[Heard] = []

    async def sound(self, spec: SoundSpec) -> Path | None:
        if self.listener is None or spec.kind == "music":
            return await self.studio.sound(spec)
        for variant in range(self.listener.listener.max_attempts):
            attempt = SoundSpec(**{**spec.__dict__, "variant": variant})
            path = await self.studio.sound(attempt)
            heard = await self.listener.hear(attempt, self.studio.files_of(attempt)[0])
            self.checks.append(heard)
            if heard.accepted:
                return path
        return None
