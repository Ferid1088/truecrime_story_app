"""How a language writes the names of a case, once: the film's own name map (the adaptation of the English film lists every name it wrote, `narrative_structure.perspective.names`) is the case's spelling of a name in
that language, and the title, cover text, description and tag writers are told to use it, so the name reads the same in the title, the tags, the labels and the spoken text.

A map entry that is a trap is not handed on: a name of several words whose last word is written like another listed word ("Sarah Mayhew" -> "سارة مايو", where مايو is the month May, which the map also lists for "May"). The adaptation
refuses such a map (`collisions`), and the writers are told to spell that name letter by letter from its sounds."""

from __future__ import annotations

import json
import re

from sqlalchemy.orm import Session

from app.db.models import Case, StoryVersion

_WORD = re.compile(r"[\w'’-]+")


def collisions(written: dict[str, str]) -> dict[str, str]:
    """{a name of several words: the other listed word its last word is written like}: the name is spelled as a different word."""
    single = {value.strip(): key for key, value in written.items() if value and len(key.split()) == 1}
    out: dict[str, str] = {}
    for key, value in written.items():
        words = _WORD.findall(value or "")
        if len(key.split()) > 1 and len(words) > 1 and (other := single.get(words[-1])) and other.lower() not in key.lower().split():
            out[key] = other
    return out


def for_case(db: Session, case: Case, language: str) -> dict[str, str]:
    """The names of the case's people and labels as the language's film writes them, without the entries `collisions` finds ({} when the language has no adapted film yet)."""
    names: dict = {}
    for version in db.query(StoryVersion).filter(StoryVersion.case_id == case.id, StoryVersion.language == language, StoryVersion.narrative_structure.isnot(None)).order_by(StoryVersion.id.desc()):
        names = (json.loads(version.narrative_structure or "{}").get("perspective") or {}).get("names") or {}
        if names:
            break
    if not names:
        return {}
    known = {w.lower() for text in [*json.loads(case.people_json or "[]"), *json.loads(case.aliases_json or "[]")] for w in _WORD.findall(str(text))}
    bad = collisions(names)
    return {key: value for key, value in names.items() if key not in bad and any(w.lower() in known for w in _WORD.findall(key))}
