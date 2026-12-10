"""The owner's approved texts of the source language (English) are the source of every other language's film title, cover texts and Short titles. `propagate` writes each other language's version of them with one
request per language (`texts_source_writer`), judges them against the owner's theme rule and stores them as the language's texts. The film's title of a film that is already published is not written: it is reported
under `locked` for an explicit title revision. Nothing here makes a cover or touches a platform."""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.agents.runner import run_agent
from app.core.ai_config import ai_config
from app.covers import compose as C
from app.covers import proposals as P
from app.covers import text_gate as TG
from app.covers import title_rules as TR
from app.covers import theme_gate as TH
from app.db.models import AppSetting, Case
from app.services.tracking import stamp_run, track_run
from app.shortform import pack as PK
from app.utils import utc_now


class SourceTextsError(RuntimeError):
    pass


def _key(case_id: int) -> str:
    return f"texts:from_source:{case_id}"


def state(db: Session, case_id: int) -> dict:
    row = db.get(AppSetting, _key(case_id))
    return json.loads(row.value_json) if row is not None else {"state": "idle"}


def _save(db: Session, case_id: int, data: dict) -> dict:
    row = db.get(AppSetting, _key(case_id)) or AppSetting(key=_key(case_id))
    row.value_json, row.updated_at = json.dumps(data, ensure_ascii=False), utc_now()
    db.add(row)
    db.commit()
    return data


async def propagate(db: Session, case: Case, gen, languages: list[str] | None = None) -> dict:
    """The versions of the released source texts in every other language (or `languages`). Returns, and keeps, {state, languages, done, written, locked, refused, failed, error}."""
    if PK.settled_source(db, case) is None:
        raise SourceTextsError(f"The {PK.source_language()} texts are not approved yet (every text must pass the theme rule and be released).")
    source = PK.source_language()
    targets = [code for code in (languages or ai_config.creative_pack.languages) if code != source]
    items = [item for item in TG.items(db, case, source) if item["text"].strip()]
    result: dict = {"state": "running", "started_at": utc_now().isoformat(), "languages": targets, "done": [], "written": {}, "locked": [], "refused": [], "failed": [], "error": None}
    _save(db, case.id, result)
    for code in targets:
        try:
            await _one_language(db, case, gen, source, code, items, result)
            result["done"].append(code)
        except Exception as exc:  # one language failing never stops the others; the error is kept and shown
            db.rollback()
            result["failed"].append({"language": code, "why": str(exc)[:300]})
        _save(db, case.id, result)
    result["state"] = "done" if not result["failed"] else "done_with_errors"
    result["finished_at"] = utc_now().isoformat()
    return _save(db, case.id, result)


def _texts_of(data) -> dict[str, str]:
    return {str(t.get("id")): " ".join(str(t.get("text") or "").split()) for t in (data or {}).get("texts") or [] if isinstance(t, dict)}


async def _one_language(db: Session, case: Case, gen, source: str, code: str, items: list[dict], result: dict) -> None:
    payload = {"source_language": PK.LANGUAGE_NAMES.get(source, source), "target_language": PK.LANGUAGE_NAMES.get(code, code),
               "texts": [{"id": f"{i['kind']}:{i['key']}", "kind": i["kind"], "text": i["text"]} for i in items],
               "name_rule": TR.name_rule(db, case), "discouraged_words": TR.discouraged_words(code),
               "limits": {"cover_text": TG._limits("cover_text"), "short_title": TG._limits("short_title"), "film_title": TG._limits("film_title"), "description": TG._limits("description")}}
    with track_run(db, case.id, f"Texts from {source} ({code})", input_summary=f"{len(items)} texts") as run:
        data, res = await run_agent("texts_source_writer", gen, json.dumps(payload, ensure_ascii=False))
        stamp_run(run, res, ai_config.agents["texts_source_writer"].role)
    written = _texts_of(data)
    too_long = [{"id": ident, "kind": ident.split(":")[0], "text": text, "problem": problems[0]} for ident, text in written.items()
                if (problems := [*(C.title_issues(text) if ident.startswith("cover_text:") else []), *filter(None, [TR.refusal(text, code), TR.cover_refusal(text, case) if ident.startswith("cover_text:") else None])])]
    if too_long:                                                                                      # one more try: the writer fixes what broke a limit or used a discouraged word
        with track_run(db, case.id, f"Texts from {source} ({code}): shorten", input_summary=f"{len(too_long)} texts") as run:
            again, res = await run_agent("texts_source_writer", gen, json.dumps({**payload, "texts": too_long}, ensure_ascii=False))
            stamp_run(run, res, ai_config.agents["texts_source_writer"].role)
        written.update(_texts_of(again))
    wanted = [i for i in items if written.get(f"{i['kind']}:{i['key']}")]
    verdicts = await TH.judge(db, case, code, gen, [{"id": f"{i['kind']}:{i['key']}", "kind": i["kind"], "text": written[f"{i['kind']}:{i['key']}"]} for i in wanted])
    stored = 0
    for item in items:
        ident, text = f"{item['kind']}:{item['key']}", written.get(f"{item['kind']}:{item['key']}", "")
        if not text:
            result["failed"].append({"language": code, "text": item["label"], "why": "the writer gave no text"})
        elif item["kind"] == "cover_text" and (problems := C.title_issues(text)):
            result["failed"].append({"language": code, "text": item["label"], "why": problems[0]})
        elif not verdicts[ident]["ok"]:
            result["refused"].append({"language": code, "text": item["label"], "proposed": text, "why": verdicts[ident]["why"]})
        else:
            try:
                if item["kind"] == "cover_text" and P.current(db, case.id, code).get(item["key"]) is None:          # a language that has no cover proposal yet gets one
                    PK._store_cover(db, case, code, item["key"], text, [])
                    db.commit()
                else:
                    TG.edit(db, case, code, item["kind"], item["key"], text)
                stored += 1
            except TG.TextLocked:
                result["locked"].append({"language": code, "label": item["label"], "proposed": text})
            except TG.TextError as exc:
                result["failed"].append({"language": code, "text": item["label"], "why": str(exc)})
    result["written"][code] = stored
