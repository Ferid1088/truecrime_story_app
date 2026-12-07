"""The native-speech layer of a language (research data in `config/parameters/native_speech_<language>.json`): how people address each other by role and situation, the phrase patterns of typical situations (inspiration for the
writer, never sentences to paste), the dubbing guidelines, and the calques (word-for-word translations from another language) that are a hard check and a reviewer's contrast list. A language without a file has no layer
yet: nothing is checked and nothing is added to the prompt (it is reported, never failed)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from app.core.ai_config import CONFIG_DIR


@dataclass(frozen=True)
class Calque:
    id: str
    bad: str
    pattern: re.Pattern | None
    good: str
    why: str


class NativeSpeech:
    def __init__(self, language: str, data: dict):
        self.language, self.data = language, data

    @property
    def present(self) -> bool:
        return bool(self.data)

    def calques(self) -> list[Calque]:
        found = []
        for row in self.data.get("calques", []):
            pattern = row.get("pattern") or ""
            try:
                compiled = re.compile(pattern) if pattern else None
            except re.error:
                compiled = None
            found.append(Calque(str(row.get("id", "")), str(row.get("bad", "")), compiled, str(row.get("good", "")), str(row.get("why", ""))))
        return found

    def avoided_forms(self, speaker: str, addressee: str) -> list[str]:
        """The forms the research says a speaker of this class never uses to the addressee class."""
        return [f for row in self.data.get("address_forms", []) if row.get("speaker") == speaker and row.get("addressee") == addressee for f in row.get("avoid", []) if "(" not in f]

    def address_table(self) -> list[dict]:
        """The address rows as the Director sees them (who says what to whom, and what natives never say)."""
        return [{k: row.get(k) for k in ("speaker", "addressee", "situation", "forms", "avoid", "note") if row.get(k)} for row in self.data.get("address_forms", [])]

    def prompt_block(self, max_patterns: int, max_calques: int) -> str:
        """A compact block for the writer's and reviewer's prompt: the address table, `max_patterns` phrase patterns per situation, the guidelines and `max_calques` contrast pairs."""
        if not self.present:
            return ""
        out = [f"NATIVE SPEECH LAYER ({self.language}; research notes: patterns to imitate in your own words, never sentences to paste)"]
        if self.data.get("register_matrix"):
            out.append("Register: " + str(self.data["register_matrix"]))
        out += ["Guidelines:"] + [f"- {g}" for g in self.data.get("dubbing_guidelines", [])]
        out.append("How people address each other (speaker to addressee, situation: forms; avoid):")
        for row in self.data.get("address_forms", []):
            out.append(f"- {row.get('speaker')} to {row.get('addressee')}, {row.get('situation')}: {' / '.join(row.get('forms', []))}" + (f"; never {' / '.join(row['avoid'])}" if row.get("avoid") else "") + (f" ({row['note']})" if row.get("note") else ""))
        out.append("Phrase patterns by situation:")
        for row in self.data.get("phrase_patterns", []):
            patterns = [p for p in row.get("patterns", []) if p.get("verified", True)][:max_patterns]
            out.append(f"- {row.get('situation')} ({row.get('register')}): " + " | ".join(f"{p.get('fa') or p.get('text')} = {p.get('gloss')}" for p in patterns))
        out.append("Translationese to avoid (bad -> what a native says):")
        out += [f"- {c.bad} -> {c.good}" for c in self.calques()[:max_calques]]
        return "\n".join(out)


def role_class(function: str, classes: dict[str, list[str]]) -> str:
    """The address class of a cast function (the config's `dialogue.craft.address_classes`): police, or civilian for any other role."""
    low = function.lower()
    return next((k for k, words in classes.items() if any(w.lower() in low for w in words)), "civilian")


@cache
def native_speech(language: str) -> NativeSpeech:
    path = Path(CONFIG_DIR) / "parameters" / f"native_speech_{language}.json"
    if not path.exists():
        return NativeSpeech(language, {})
    return NativeSpeech(language, json.loads(path.read_text(encoding="utf-8")).get(f"native_speech_{language}", {}))
