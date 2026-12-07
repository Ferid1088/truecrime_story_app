"""The owner lessons register (`config/parameters/owner_lessons.json`): every complaint of the owner is a rule with an id, a plain description, the check that enforces it (code, critic question, listener or measurement) and an invented bad and good example. The register is
read by the owner-proxy critic (its prompt is built from it), by the tests (every lesson must name a check that exists) and by `scripts/audiodrama_lesson.py`, which appends a new lesson from a feedback text."""

from __future__ import annotations

import importlib
import json
from dataclasses import dataclass
from pathlib import Path

from app.core.ai_config import CONFIG_DIR

LESSONS_FILE = Path(CONFIG_DIR) / "parameters" / "owner_lessons.json"
KINDS = ("code", "critic", "listener")


@dataclass(frozen=True)
class Lesson:
    id: str
    source: str
    rule: str
    kind: str
    ref: str
    bad: str
    good: str

    def resolves(self) -> bool:
        """The check exists: a code check is `module:Class.method` (or `module:function`) that can be imported; a critic check is a question the critic prompt asks; the listener is the voice listener."""
        if self.kind == "code":
            module, _, path = self.ref.partition(":")
            try:
                target = importlib.import_module(module)
                for part in path.split("."):
                    target = getattr(target, part)
            except (ImportError, AttributeError):
                return False
            return True
        if self.kind == "critic":
            from app.core.prompts import prompt
            return f"[{self.ref}]" in prompt("audiodrama/owner_critic")
        return self.kind == "listener" and self.ref == "voice_listener"


def load(path: Path = LESSONS_FILE) -> list[Lesson]:
    rows = json.loads(path.read_text(encoding="utf-8"))["owner_lessons"]
    return [Lesson(r["id"], r["source"], r["rule"], r["check"]["kind"], r["check"]["ref"], r["bad"], r["good"]) for r in rows]


def append(rule: str, source: str, kind: str, ref: str, bad: str, good: str, path: Path = LESSONS_FILE) -> Lesson:
    """A new lesson at the end of the register with the next id; refused when its check does not resolve."""
    data = json.loads(path.read_text(encoding="utf-8"))
    number = max(int(r["id"][1:]) for r in data["owner_lessons"]) + 1
    lesson = Lesson(f"L{number:02d}", source, rule, kind, ref, bad, good)
    if kind not in KINDS or not lesson.resolves():
        raise ValueError(f"the check {kind}:{ref} does not exist: a lesson needs a real check (add the check or a critic question first)")
    data["owner_lessons"].append({"id": lesson.id, "source": source, "rule": rule, "check": {"kind": kind, "ref": ref}, "bad": bad, "good": good})
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return lesson
