"""The listener of the voiced lines: the audio listener model hears each dry take of a drama and says what it hears (the words, the feeling, whether it sounds like a person, any glitch), so that a take is judged by
an ear and not only by numbers. It reports; it changes nothing. Every verdict is kept beside the take, so a take is never judged twice."""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from app.agents.runner import run_agent
from app.audiodrama.agents import Staged
from app.audiodrama.models import Line, Script
from app.core.prompts import prompt, prompt_sha256


@dataclass
class VoiceHeard:
    line: str
    role: str
    scene: str
    delivery: str
    heard: str
    words: str
    feeling: str
    feeling_matches: str
    natural: bool
    glitch: str
    note: str


class VoiceListener(Staged):
    async def hear(self, script: Script, line: Line, scene: str, take: Path, tone: str, delivery: str) -> VoiceHeard:
        body = json.dumps({"language": script.language, "intended_words": line.text, "intended_feeling": tone, "intended_delivery": delivery}, ensure_ascii=False)
        audio = take.read_bytes()
        key = hashlib.sha256(audio + body.encode() + prompt_sha256("audiodrama/voice_listener").encode()).hexdigest()
        saved = take.with_suffix(".voice_heard.json")
        if saved.exists() and json.loads(saved.read_text(encoding="utf-8")).get("key") == key:
            return VoiceHeard(**json.loads(saved.read_text(encoding="utf-8"))["heard"])
        data = "data:audio/mpeg;base64," + base64.b64encode(audio).decode()
        got, _ = await self._run(f"Drama voice listener {line.id}", lambda: run_agent("audiodrama_voice_listener", self.gen, body, system=prompt("audiodrama/voice_listener"), images=[data]), "audiodrama_sound_listener")
        row = got if isinstance(got, dict) else {}
        heard = VoiceHeard(line.id, line.speaker, scene, delivery, str(row.get("heard", "")), str(row.get("words", "")), str(row.get("feeling", "")), str(row.get("feeling_matches", "")), bool(row.get("natural")),
                           str(row.get("glitch", "")), str(row.get("note", "")))
        saved.write_text(json.dumps({"key": key, "heard": asdict(heard)}, ensure_ascii=False), encoding="utf-8")
        return heard

    async def hear_all(self, script: Script, review: Path) -> list[VoiceHeard]:
        """Every voiced line of the script, in order (the takes are the review folder's `NNN_<line>_<voice>.mp3` files)."""
        files = {p.name.split("_")[1]: p for p in sorted(review.glob("[0-9][0-9][0-9]_*.mp3"))}
        found = []
        for scene in script.scenes:
            for line in (i for i in scene.items if isinstance(i, Line) and i.id in files):
                delivery = (line.marked or "").lstrip()[1:].split(">")[0].split()[0] if (line.marked or "").lstrip().startswith("<") else "neutral"
                found.append(await self.hear(script, line, scene.id, files[line.id], line.tone, delivery))
        return found
