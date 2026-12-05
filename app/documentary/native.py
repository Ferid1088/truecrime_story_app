"""The native editor's rules: what an owner corrected in a language, how a correction is added, and the prompts of the screener and the editor. The model calls are in app/agents/spoken_review.py."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from app.core.ai_config import CONFIG_DIR, NativeCorrection, ai_config
from app.core.prompts import prompt
from app.documentary.spoken import LANG_NAMES, STYLE_GUIDES

CORRECTIONS_FILE = Path(CONFIG_DIR) / "parameters" / "native_corrections.json"


def corrections(language: str) -> list[NativeCorrection]:
    """The owner's corrections of the language that go into a prompt: the newest `native_writer.corrections_in_prompt`."""
    rows = ai_config.native_corrections.get(language) or []
    return list(reversed(rows))[:ai_config.native_writer_settings().corrections_in_prompt]


def corrections_block(language: str) -> str:
    """The corrections as the end of a writer's or editor's prompt (empty while the language has none)."""
    rows = corrections(language)
    if not rows:
        return ""
    lines = "\n".join(
        f"- [{r.kind}] instead of: {r.wrong}\n  a native says: {r.right or '(cut the sentence)'}\n  why: {r.why}" for r in rows)
    return prompt("documentary/spoken/native_corrections_block").format(name=LANG_NAMES.get(language, language), lines=lines)


def _house(language: str) -> str:
    return STYLE_GUIDES.get(language, STYLE_GUIDES["en"])


def review_system_prompt(language: str) -> str:
    """The rules every call of the checks shares, for a language: its house style and the owner's corrections of that language. The same for every call of a case and language."""
    return prompt("documentary/spoken/review_shared").format(
        name=LANG_NAMES.get(language, language), kinds=", ".join(ai_config.native_writer_settings().kinds),
        house=_house(language)) + corrections_block(language)


def review_prefix(language: str, source: dict[str, str] | None) -> str:
    """The stable start of EVERY call of the checks of a case and language, review and verify alike (the shared rules, the owner's corrections, the source beats),
    so that the provider's prompt cache serves them all. What differs (the task and the beats under review) comes after it."""
    system = review_system_prompt(language)
    if not source:
        return system
    beats = [{"beat_id": beat_id, "source": text} for beat_id, text in source.items()]
    return system + "\n\nSOURCE BEATS (JSON; the same in every call)\n" + json.dumps(beats, ensure_ascii=False)


def reviewer_task(language: str, mode: str) -> str:
    """The task line of a review call (after the shared prefix): mode "review" corrects, "verify" only checks. The literal English back-translation of every beat is asked for only when
    config spoken.review_back_translation is on."""
    name = LANG_NAMES.get(language, language)
    back = (f' Also give "back_translation" on every beat: the beat translated literally into English, word by word, keeping the order and the images (an idiom first literally, then what it means in {name} in brackets).'
            if ai_config.spoken.review_back_translation else "")
    return prompt("documentary/spoken/reviewer_task").format(mode=mode, max_problems=ai_config.spoken.max_style_problems, back_translation=back)


_NOT_SPOKEN = re.compile(r"[\u200c\u200b\u064b-\u0652\u0670\u0640]")
_QUOTED = re.compile(r"«([^»]+)»")


def _plain(text: str) -> str:
    """A text in a form to find a phrase in: no zero-width joiner, no short-vowel sign, one space between words."""
    return " ".join(_NOT_SPOKEN.sub("", text or "").split())


def known_wrong(language: str, text: str) -> list[dict]:
    """The owner's corrections of the language whose wrong wording stands in the text, found as plain strings (free, no model): {"type", "quote" (the corrected phrase's wrong
    wording as it stands in the text), "why", "native_says"}. A correction quotes its wrong wording between « and »; one without quotes is matched as a whole."""
    plain = _plain(text)
    found = []
    for row in ai_config.native_corrections.get(language) or []:
        for phrase in _QUOTED.findall(row.wrong) or [row.wrong]:
            phrase = _plain(phrase).strip(" .؟?!،,")
            if len(phrase) >= 4 and phrase in plain:
                found.append({"type": row.kind, "quote": phrase, "why": row.why, "native_says": row.right})
    return found


def corrections_version(language: str) -> str:
    """A short fingerprint of what the owner has corrected in the language: a verdict about a beat is valid only for the corrections it was made with."""
    return hashlib.sha256(corrections_block(language).encode("utf-8")).hexdigest()[:12]


def add_correction(language: str, wrong: str, right: str, kind: str, why: str, path: Path | None = None) -> NativeCorrection:
    """Write an owner's correction into the config file (a correction of the same `wrong` text replaces the old one) and into the running config.
    From the next text on, every writer and the editor of the language know it."""
    row = NativeCorrection(wrong=wrong.strip(), right=right.strip(), kind=kind, why=why.strip())
    if language not in ai_config.spoken.languages:
        raise ValueError(f"unknown language {language!r}")
    if kind not in ai_config.native_writer_settings().kinds:
        raise ValueError(f"unknown kind {kind!r}; the kinds are {ai_config.native_writer_settings().kinds}")
    target = path or CORRECTIONS_FILE
    data = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {}
    rows = [r for r in data.setdefault("native_corrections", {}).setdefault(language, []) if r["wrong"] != row.wrong]
    rows.append(row.model_dump())
    data["native_corrections"][language] = rows
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    ai_config.native_corrections[language] = [r for r in ai_config.native_corrections.get(language, []) if r.wrong != row.wrong] + [row]
    return row
