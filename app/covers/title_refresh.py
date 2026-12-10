"""The description and tags of a published film written again under the owner's title rules while its approved title and cover text stand (owner order 2026-12-10, docs/title_cover_playbook.md).

The writer, the judge and the code checks are the Title Review gate's own (`title_preview`, `theme_gate`, `youtube_description.check`, `tags.validate`); a text the code or the judge refuses is written again with the reason
until it passes or `rounds` is used up. What this module returns is a draft; `store_english` puts the owner-approved English texts into the stores the app reads (the film's identity, the cover proposal, the description draft)."""

from __future__ import annotations

import json
import re

from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.covers import description_draft as DD
from app.covers import source_texts as ST
from app.covers import text_gate as TG
from app.covers import theme_gate as TH
from app.covers import title_preview as TP
from app.covers import title_rules as TR
from app.db.models import Case, VideoTagSet
from app.documentary import youtube_description as YD
from app.naming.context import build_context
from app.tags import dossier as TD
from app.tags import service as TS
from app.utils import utc_now


def narrative_errors(db: Session, case: Case, language: str, text: str, title: str | None) -> list[str]:
    """What code finds against a description's narrative (the checks of `youtube_description.check`, errors only)."""
    dossier = TD.build(db, case, language)
    known = {w.casefold() for w in YD.LATIN_TAG.findall(" ".join(dossier["evidence_text"].values()))} | dossier["known_words"]
    return [i["message"] for i in YD.check(YD.clean_narrative(text), case, language, title, known) if i["severity"] == "error"]


async def draft_description(db: Session, case: Case, gen, title: str, cover: str, *, rounds: int = 4) -> dict:
    """{text, passed, rounds_used, code, judge}: the English description, written again with the reasons while code or the judge refuses it."""
    gen = TP._Metered(gen)
    rule, story, ctx = TR.name_rule(db, case), TH.story_of(db, case), build_context(db, case)
    text, refused, why, verdict, code = "", "", "", {"ok": None, "why": "not judged"}, []
    for used in range(rounds + 1):
        text = await TP._write(case, gen, rule, story, "description", [title, cover], refused, why)
        code = [*TP._checked(case, ctx, "description", text), *narrative_errors(db, case, TP.LANGUAGE, text, title)]
        verdict = (await TP._judge(case, gen, rule, story, [{"id": "description:film", "kind": "description", "text": text}])).get("description:film", {"ok": None, "why": "no verdict"})
        if not code and verdict.get("ok") is True:
            return {"text": text, "passed": True, "rounds_used": used, "code": code, "judge": verdict, "usage": gen.cost()}
        refused, why = text, "; ".join([*code, str(verdict.get("why") or "")]).strip("; ")
    return {"text": text, "passed": False, "rounds_used": rounds, "code": code, "judge": verdict, "usage": gen.cost()}


def store_english(db: Session, case: Case, title: str, cover: str, description: str) -> None:
    """The owner-approved English film title (an explicit revision of the published title), cover text (a newer owner proposal) and description draft."""
    TG.edit(db, case, TP.LANGUAGE, "film_title", "film", title, revise=True)
    TG.edit(db, case, TP.LANGUAGE, "cover_text", "long", cover)
    TG.edit(db, case, TP.LANGUAGE, "description", "film", description)


QUOTED = re.compile(r"[„“«\"']([^„“”«»\"']{6,})[”»\"']")


def call_to_action(old: str, old_titles: list[str], new_title: str) -> str:
    """The film's call to action for the new description: the old one, with the film's title in it (a quoted title, or the old title as it stands) replaced by the new title; one without a title stays as it is."""
    for title in old_titles:
        if title and title in old:
            return old.replace(title, new_title)
    return QUOTED.sub(lambda m: m.group(0).replace(m.group(1).strip(), new_title), old, count=1)


def caption_of(language: str, narrative: str, cta: str) -> str:
    """The description's text before its hashtags and chapters (which `compose_description` adds): the narrative, the AI-narration notice of the language and the call to action."""
    notice = (ai_config.description_settings().disclosure.get(language) or ai_config.description_settings().disclosure["en"])["narration"]
    return "\n\n".join(p for p in (YD.clean_narrative(narrative), notice, cta.strip()) if p)


def store_tags(db: Session, case: Case, language: str, made: dict) -> VideoTagSet:
    """The generator's result as the approved tag set of the language (the owner ordered the refresh; a list with an error in its report is never approved)."""
    if not made["report"]["ok"]:
        raise ValueError("The tags have errors: " + "; ".join(i["message"] for i in made["report"]["issues"] if i["severity"] == "error")[:400])
    row = TS.row_of(db, case.id, language) or VideoTagSet(case_id=case.id, language=language)
    row.tags_json, row.origin, row.approval, row.approved_at, row.candidate_json = TS._dump(made["tags"]), "ai", "approved", utc_now(), None
    row.char_count, row.source_fingerprint, row.generation_status, row.error = made["report"]["char_count"], made["fingerprint"], "done", None
    row.validation_json = json.dumps({"fixes": made["fixes"], "warnings": made["warnings"], "report": made["report"]}, ensure_ascii=False)
    row.generated_at, row.generation_model, row.generator_version = utc_now(), made.get("model"), ai_config.tags_settings().generator_version
    db.add(row)
    db.commit()
    return row


async def adapt_films(db: Session, case: Case, gen, language: str, *, rounds: int = 3, only: set[str] | None = None) -> dict:
    """The film's title, cover text and description of `language`, adapted from the released English ones by the source writer (the Title Review path, `source_texts`), Shorts left alone. A text the
    writer, code or the judge refused is asked for again, alone, up to `rounds` times; `only` limits it to the texts with those labels. {stored, locked: {label: text}, open: [labels still not stored]}; the film title of a published film is `locked` (the
    identity changes only through an explicit revision)."""
    items = [i for i in TG.items(db, case, TP.LANGUAGE) if i["text"].strip() and i["key"] in ("film", "long") and (only is None or i["label"] in only)]
    result: dict = {"state": "running", "languages": [language], "done": [], "written": {}, "locked": [], "refused": [], "failed": []}
    wanted, locked = list(items), {}
    for _ in range(rounds):
        result["refused"], result["failed"], result["locked"] = [], [], []
        await ST._one_language(db, case, gen, TP.LANGUAGE, language, wanted, result)
        locked.update({x["label"]: x["proposed"] for x in result["locked"]})
        failing = {p.get("text") for p in [*result["refused"], *result["failed"]]}
        wanted = [i for i in wanted if i["label"] in failing]
        if not wanted:
            break
    return {"stored": result["written"].get(language, 0), "locked": locked, "open": [i["label"] for i in wanted],
            "problems": [*result["refused"], *result["failed"]]}


TITLE_MAX = 100
DESCRIPTION_MAX_BYTES = 5000


def problems_of(case: Case, language: str, title: str, cover: str, description: str, tags: list[str]) -> list[str]:
    """What code finds against the texts that would go online for one film (the owner's rules and YouTube's limits): discouraged words in any text, a name in the cover text, a statement of guilt in a case that
    is not solved (title, cover text, description and every tag, the title gate's own rule), the lengths of the title (100 characters), the cover text (`covers.title` words), the description (5000 bytes) and the tags (500
    characters, as YouTube counts them)."""
    from app.covers import compose as C
    from app.naming import gates as G
    from app.youtube_publishing.uploader import tag_length

    ctx = {"claim_limits": {"may_state_guilt": case.resolution_status == "SOLVED"}}
    found = [f"{kind}: {reason}" for kind, text in (("title", title), ("cover text", cover), ("description", description), *(("tag", t) for t in tags)) if (reason := TR.refusal(text, language))]
    found += [f"{kind} {text!r}: {reason}" for kind, text in (("title", title), ("cover text", cover), ("description", description), *(("tag", t) for t in tags)) if (reason := G.gate_epistemic(text, language, ctx))]
    found += [f"cover text: {issue}" for issue in C.title_issues(cover)]
    if reason := TR.cover_refusal(cover, case):
        found.append(f"cover text: {reason}")
    if not title or len(title) > TITLE_MAX:
        found.append(f"title has {len(title)} characters (1 to {TITLE_MAX})")
    if len(description.encode("utf-8")) > DESCRIPTION_MAX_BYTES:
        found.append(f"description has {len(description.encode('utf-8'))} bytes (limit {DESCRIPTION_MAX_BYTES})")
    if tag_length(tags) > ai_config.tags_settings().max_chars:
        found.append(f"tags use {tag_length(tags)} of {ai_config.tags_settings().max_chars} characters")
    return found
