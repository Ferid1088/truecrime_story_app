"""The owner's rules for the words and names of every title, cover text and description (config creative_pack.title_rules, docs/title_cover_playbook.md).

Words: a title or cover text that holds a discouraged word of its language (rape, sex and the like: they suppress reach and ads) is blocked by code with the safe words to use instead; the block is
reported, never dropped silently. Names: the victim's name may stand in a film title, a Short title and a cover text (switch `victim_name_in_title`); for a known serial killer's case the culprit's
name stands instead (`serial_killer_name_instead`). Code cannot tell a victim from a culprit (the case record holds names without roles), so it hands the writers the rule and
the signals, and they apply it to the story."""

from __future__ import annotations

import json
import re
from functools import lru_cache

from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.db.models import Case, Source


def _rules():
    return ai_config.creative_pack.title_rules


@lru_cache(maxsize=None)
def _compiled(language: str) -> tuple[tuple[re.Pattern, tuple[str, ...]], ...]:
    entries = _rules().discouraged_words.get(language, [])
    return tuple((re.compile(rf"(?<!\w)(?:{e.pattern})", re.IGNORECASE), tuple(e.use)) for e in entries)


def discouraged(text: str, language: str) -> list[dict]:
    """[{word, use}] for every discouraged word of `language` in the text ("use": the safe words)."""
    return [{"word": m.group(0), "use": list(use)} for pattern, use in _compiled(language) for m in pattern.finditer(text or "")]


def discouraged_words(language: str) -> list[dict]:
    """The language's discouraged-word rules as the writers read them: [{pattern, use}]."""
    return [{"pattern": e.pattern, "use": e.use} for e in _rules().discouraged_words.get(language, [])]


def refusal(text: str, language: str) -> str | None:
    """The reason a title, cover text or description is blocked (naming the words and the safe ones), or None."""
    found = discouraged(text, language)
    if not found:
        return None
    words = ", ".join(sorted({f["word"].casefold() for f in found}))
    alternatives = ", ".join(dict.fromkeys(a for f in found for a in f["use"]))
    return f"contains the discouraged word(s) {words} (they suppress reach and ads)" + (f"; say instead: {alternatives}" if alternatives else "")


@lru_cache(maxsize=None)
def _dark(language: str) -> tuple[tuple[re.Pattern, tuple[str, ...]], ...]:
    entries = ai_config.description_settings().dark_words.get(language, [])
    return tuple((re.compile(rf"(?<!\w)(?:{e.pattern})", re.IGNORECASE), tuple(e.use)) for e in entries)


def dark_words(language: str) -> list[dict]:
    """The language's dark-word rules for a description as the writers read them: [{pattern, use}] (config description.dark_words)."""
    return [{"pattern": e.pattern, "use": e.use} for e in ai_config.description_settings().dark_words.get(language, [])]


def dark_refusal(text: str, language: str) -> str | None:
    """The reason a description is refused for a graphic or dark word (sexual violence, dismemberment, gore; naming the words and the softer ones), or None. The discouraged words are `refusal`'s."""
    found = [(m.group(0), use) for pattern, use in _dark(language) for m in pattern.finditer(text or "")]
    if not found:
        return None
    words = ", ".join(sorted({w.casefold() for w, _ in found}))
    alternatives = ", ".join(dict.fromkeys(a for _, use in found for a in use))
    return f"contains the dark or graphic word(s) {words} (a description is soft)" + (f"; say instead: {alternatives}" if alternatives else "")


def _aliases(case: Case) -> list[str]:
    return [str(a) for a in json.loads(case.aliases_json or "[]")]


def known_killer(case: Case) -> bool:
    """A serial killer's case: a known label of the case (alias) holds one of `serial_killer_alias_markers`, or its summary one of `serial_killer_summary_phrases`."""
    rules = _rules()
    if not rules.serial_killer_name_instead:
        return False
    aliases, summary = " ".join(_aliases(case)).casefold(), (case.summary or "").casefold()
    return any(m.casefold() in aliases for m in rules.serial_killer_alias_markers) or any(p.casefold() in summary for p in rules.serial_killer_summary_phrases)


def fame_sources(db: Session, case: Case) -> list[str]:
    """Titles of the research sources on a fame domain (Wikipedia) that name a person of the case: a fame signal the writers weigh."""
    rules = _rules()
    people = [p.casefold() for p in json.loads(case.people_json or "[]") if len(str(p)) > 3]
    rows = db.query(Source).filter(Source.case_id == case.id).all()
    return [r.title for r in rows if any(d in (r.url or "") for d in rules.fame_source_domains) and any(p in (r.title or "").casefold() for p in people)]


def names_in(text: str, case: Case) -> list[str]:
    """The words of a text that are a name of a person or place of the case (people, location, country): a cover text may hold none (owner decision 2026-12-10)."""
    skip = ai_config.tags_settings().required_names.skip_markers           # an entry of the case record that is a role ("Unidentified teenage girl (victim)"), not a name
    names = [*(n for n in json.loads(case.people_json or "[]") if not any(m in str(n).casefold() for m in skip)), case.location or "", case.country or ""]
    words = {w.casefold() for n in names for w in re.findall(r"[\w’-]+", str(n)) if len(w) > 2}
    return sorted(w for w in {t.casefold() for t in re.findall(r"[\w’-]+", text or "")} if w in words)


def cover_refusal(text: str, case: Case) -> str | None:
    """The reason a cover text is blocked for a name in it, or None."""
    found = names_in(text, case)
    return f"a cover text holds no name; it names {', '.join(found)} (use a role: the young woman, the husband)" if found else None


def name_rule(db: Session, case: Case) -> dict:
    """What the writers are told about names in a title, cover text or description: {victim_name_in_title, killer_name_instead, known_labels, fame_sources, cover_text_names (always false)}."""
    rules = _rules()
    return {"victim_name_in_title": rules.victim_name_in_title, "killer_name_instead": known_killer(case), "known_labels": _aliases(case), "fame_sources": fame_sources(db, case), "cover_text_names": False,
            "may_state_guilt": (case.resolution_status or "") == "SOLVED", "resolution_status": case.resolution_status or "UNKNOWN"}
