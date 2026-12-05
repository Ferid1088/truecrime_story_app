"""The native editor's rules: what an owner corrected in a language, how a correction is added, and the prompts of the reviewer. The model calls are in app/agents/spoken_review.py."""

from __future__ import annotations

import json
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


def reviewer_system_prompt(language: str) -> str:
    """The reviewer's instructions for a language: its house style and the owner's corrections of that language. The same for every call of a case and language."""
    return prompt("documentary/spoken/reviewer").format(
        name=LANG_NAMES.get(language, language), kinds=", ".join(ai_config.native_writer_settings().kinds),
        max_problems=ai_config.spoken.max_style_problems, house=STYLE_GUIDES.get(language, STYLE_GUIDES["en"])) + corrections_block(language)


def reviewer_prefix(language: str, source: dict[str, str] | None) -> str:
    """The stable start of every reviewer call of a case and language (so that the provider's prompt cache serves all rounds): the instructions, then the English source
    beats. What changes from round to round (the beats under review) comes after it."""
    prefix = reviewer_system_prompt(language)
    if source:
        beats = [{"beat_id": beat_id, "source": text} for beat_id, text in source.items()]
        prefix += "\n\nSOURCE BEATS (JSON; the same in every round)\n" + json.dumps(beats, ensure_ascii=False)
    return prefix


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
