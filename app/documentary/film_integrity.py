"""Two hard gates over the spoken text of every film in every language (owner order 2026-12-09):

1. THE DISCLOSURE: the first sentence the narrator says is that the film is based on a true story and that some scenes and dialogues are reconstructed, in the language's own words (config `spoken.disclosure`).
   It is put in by the program (`ensure_disclosure`: the first paragraph of the first beat, a paragraph of its own), never left to a model, and `disclosure_issues` fails a spoken text that does not start with it.
2. THE POIROT RULE over the whole text: no name the story withholds is said before the act that reveals it (the victim from act 2, the culprits from act 6, as the case's story plan says) in any beat of the spoken
   text, in a person's turn or a lead-in, nor in anything else the viewer reads or hears (the opening, overlays, subtitles, chapter titles: `text_issues`)."""

from __future__ import annotations

import json
import re

from sqlalchemy.orm import object_session

from app.agents.story import (
    _paragraphs,
    save_story_version,
    stored_sections,
    structure_without_text,
)
from app.audiodrama.film_perspective import KEPT, FilmPerspective
from app.core.ai_config import ai_config
from app.db.models import Case, StoryVersion
from app.documentary.spoken import _fold

_WORD = re.compile(r"[\w']+")
_SENTENCE = re.compile(r"(?<=[.!?؟…;؛])\s+")


class DisclosureMissing(RuntimeError):
    """The spoken text does not begin with the disclosure."""


class PoirotViolation(RuntimeError):
    """A withheld name is said before the act that reveals it."""


def disclosure(language: str, master: StoryVersion | None = None) -> str:
    """The language's disclosure sentence (config spoken.disclosure); for the language of an owner-written story that opens with its own disclosure, the owner's words (`app/services/owner_story.py`): the app never adds a second one."""
    own = (json.loads(master.critic_notes or "{}").get("owner_story") or {}).get("disclosure") if master is not None and master.language == language else None
    if own:
        return own
    text = ai_config.spoken.disclosure.get(language)
    if not text:
        raise DisclosureMissing(f"no disclosure text is configured for {language!r} (config spoken.disclosure): no film in this language is made without one")
    return text


def _start(text: str, language: str, master: StoryVersion | None = None) -> bool:
    return _fold_text(text).startswith(_fold_text(disclosure(language, master)))


def master_of(version: StoryVersion) -> StoryVersion | None:
    session = object_session(version)
    return session.get(StoryVersion, version.master_version_id) if session is not None and version.master_version_id else None


def _fold_text(text: str) -> str:
    return " ".join(_fold(w) for w in _WORD.findall(text or ""))


def disclosure_issues(version: StoryVersion, language: str) -> list[str]:
    """What is wrong with the first words of a spoken text: they are not the language's disclosure."""
    sections = stored_sections(version)
    first = _paragraphs(sections[0]["text"])[0] if sections and sections[0]["text"].strip() else ""
    master = master_of(version)
    if not _start(first, language, master):
        return [f"the spoken text must begin with the disclosure «{disclosure(language, master)}» (it begins «{first[:80]}»)"]
    return []


def _is_disclosure_like(paragraph: str, master: StoryVersion) -> bool:
    """The paragraph is the spoken form of the owner's own disclosure (it holds every marker of config owner_story.disclosure_markers)."""
    folded = _fold_text(paragraph)
    return all(_fold_text(m) in folded for m in ai_config.owner_story.disclosure_markers)


def ensure_disclosure(db, case: Case, master: StoryVersion, version: StoryVersion, language: str) -> StoryVersion:
    """`version` itself when it already begins with the disclosure, else a new spoken version saved from it with the disclosure as its own first paragraph."""
    if not ai_config.spoken.disclosure_required or not disclosure_issues(version, language):
        return version
    struct = json.loads(version.narrative_structure or "{}")
    sections = stored_sections(version)
    rows = _paragraphs(sections[0]["text"])
    if disclosure(language, master) != disclosure(language) and rows and _is_disclosure_like(rows[0], master):
        rows[0] = disclosure(language, master)          # the owner's story opens with his own disclosure: the writer's version of that paragraph is put back in his words, nothing is added
    else:
        rows.insert(0, disclosure(language, master))          # a paragraph of its own: the narrator's, the first thing that is said (a person may tell the paragraph after it)
    new = [{"id": sections[0]["id"], "text": "\n\n".join(rows)}, *[{"id": s["id"], "text": s["text"]} for s in sections[1:]]]
    plan = structure_without_text(json.loads(master.narrative_structure or "{}"))
    extra = {**{k: struct[k] for k in KEPT if k in struct}, **{k: struct[k] for k in ("perspective", "perspective_source_version_id", "adapted_from_version_id") if k in struct}}
    saved = save_story_version(
        db, case, plan, new, "\n\n".join(s["text"] for s in new), 0.0, None, "not_evaluated", json.loads(version.critic_notes or "{}"), language, None, kind="spoken",
        master_version_id=master.id, native_quality_score=version.native_quality_score,
        semantic_consistency_score=version.semantic_consistency_score, factual_consistency_score=version.factual_consistency_score, extra_structure=extra)
    remaining = disclosure_issues(saved, language)
    if remaining:
        raise DisclosureMissing("; ".join(remaining))
    return saved


def withheld(db, case: Case, struct: dict) -> tuple[dict[str, int], dict[str, int]]:
    """(each withheld name word -> the act that reveals it, each beat -> its act) of a spoken version's film."""
    return FilmPerspective._poirot(db, case, struct)


def text_issues(text: str, act: int, names: dict[str, int], written: dict[str, str] | None = None) -> list[tuple[str, int]]:
    """The withheld names that `text` says although the act `act` it belongs to comes before the act that reveals them (0 = before the story: the opening); `written` holds a name's other spellings."""
    said = {_fold(w) for w in _WORD.findall(text or "")}
    for name, form in (written or {}).items():
        if all(_fold(w) in said for w in _WORD.findall(form)) and _WORD.findall(form):
            said.add(name)
    return [(name, reveal) for name, reveal in names.items() if name in said and act < reveal]


def poirot_issues(db, case: Case, version: StoryVersion) -> list[str]:
    """Every beat's paragraphs of the spoken text (the narrator's, the people's and the lead-ins) against the act of the beat."""
    names, beat_acts = withheld(db, case, json.loads(version.narrative_structure or "{}"))
    found = []
    for section in stored_sections(version):
        for n, paragraph in enumerate(_paragraphs(section["text"]), 1):
            for name, reveal in text_issues(paragraph, beat_acts.get(section["id"], 0), names):
                found.append(f"{section['id']} paragraph {n}: «{name}» is said before act {reveal} reveals it")
    return found


def assert_clean(db, case: Case, version: StoryVersion, language: str) -> None:
    """The gate: a spoken text without the disclosure or with a withheld name before its act does not go on."""
    problems = (disclosure_issues(version, language) if ai_config.spoken.disclosure_required else []) + poirot_issues(db, case, version)
    if problems:
        raise PoirotViolation("; ".join(problems[:10])) if any("is said before" in p for p in problems) else DisclosureMissing("; ".join(problems))


def script_issues(db, case: Case, version: StoryVersion, script: dict) -> list[str]:
    """The production script's subtitles and overlays against the act that is playing (before the first beat: act 0, the opening), and the opening's own text."""
    names, beat_acts = withheld(db, case, json.loads(version.narrative_structure or "{}"))
    beats = sorted(script.get("beats") or [], key=lambda b: b["start"])

    def act_at(t: float) -> int:
        playing = [b for b in beats if b["start"] <= t]
        return beat_acts.get(playing[-1]["beat_id"], 0) if playing else 0

    found = []
    for kind, rows in (("subtitle", script.get("subtitles") or []), ("overlay", [o for o in script.get("overlays") or [] if o.get("kind") != "credit"])):
        for row in rows:
            for name, reveal in text_issues(str(row.get("text") or ""), act_at(float(row.get("start") or 0.0)), names):
                found.append(f"{kind} at {float(row.get('start') or 0.0):.0f}s: «{name}» before act {reveal}")
    from app.db.models import FilmOpening

    opening = (db.query(FilmOpening).filter(FilmOpening.case_id == case.id, FilmOpening.language == version.language, FilmOpening.status != "archived").order_by(FilmOpening.id.desc()).first())
    if opening is not None:
        said = json.loads(opening.opening_json or "{}")
        for label in ("hook", "context"):
            found += [f"opening {label}: «{name}» before act {reveal}" for name, reveal in text_issues(str(said.get(label) or ""), 0, names)]
    return found


def assert_script_clean(db, case: Case, version: StoryVersion, script: dict) -> None:
    problems = script_issues(db, case, version, script)
    if problems:
        raise PoirotViolation("; ".join(problems[:10]))
