"""The owner's theme rule for every title and cover text. Drafts remain visible when the judge refuses them, but cannot be released. The automatic rewrite path tries refused texts again and
reports those it cannot fix. Verdicts are kept per case and language by text hash, so a text is judged once."""

from __future__ import annotations

import hashlib
import json

from sqlalchemy.orm import Session

from app.agents.runner import run_agent
from app.core.ai_config import ai_config
from app.covers import title_rules
from app.db.models import AppSetting, Case, StoryVersion
from app.services.tracking import stamp_run, track_run
from app.utils import utc_now


class ThemeError(RuntimeError):
    pass


def _key(case_id: int, language: str) -> str:
    return f"texts:theme:{case_id}:{language}"


def _hash(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()[:24]


def _saved(db: Session, case_id: int, language: str) -> dict[str, dict]:
    row = db.get(AppSetting, _key(case_id, language))
    return json.loads(row.value_json) if row is not None else {}


def _keep(db: Session, case_id: int, language: str, verdicts: dict[str, dict]) -> None:
    row = db.get(AppSetting, _key(case_id, language))
    if row is None:
        row = AppSetting(key=_key(case_id, language))
        db.add(row)
    row.value_json, row.updated_at = json.dumps(verdicts, ensure_ascii=False), utc_now()
    db.commit()


def story_of(db: Session, case: Case) -> str:
    """The approved English story the judge and the writer rely on (cut to `theme_gate.story_chars`)."""
    row = (db.query(StoryVersion).filter(StoryVersion.case_id == case.id, StoryVersion.kind == "final", StoryVersion.language == "en")
           .order_by(StoryVersion.id.desc()).first())
    if row is None or not (row.story_text or "").strip():
        raise ThemeError(f"case {case.id} has no English final story to judge its texts against")
    return row.story_text[:ai_config.covers_settings().theme_gate.story_chars]


def exempt(case_id: int) -> bool:
    """A case the owner took out of the rule (`theme_gate.exempt_case_ids`): its texts count as passed, none is judged."""
    return case_id in ai_config.covers_settings().theme_gate.exempt_case_ids


def direction(case_id: int) -> str:
    """The owner's own direction for the titles and cover texts of this case (`theme_gate.case_directions`), or ''."""
    return ai_config.covers_settings().theme_gate.case_directions.get(case_id, "")


def _passed(texts: list[dict]) -> dict[str, dict]:
    return {t["id"]: {"ok": True, "why": "the owner took this case out of the theme rule"} for t in texts if t["text"].strip()}


def _blocked(db: Session, case_id: int, language: str, texts: list[dict]) -> dict[str, dict]:
    """The texts refused by code, whatever any judge says: a discouraged word (config creative_pack.title_rules) with the safe words, and a name of the case in a cover text."""
    case = db.get(Case, case_id)
    out = {}
    for t in texts:
        if not t["text"].strip():
            continue
        reason = title_rules.refusal(t["text"], language) or (title_rules.cover_refusal(t["text"], case) if t["kind"] == "cover_text" else None)
        if reason:
            out[t["id"]] = {"ok": False, "why": reason}
    return out


def verdicts_of(db: Session, case_id: int, language: str, texts: list[dict]) -> dict[str, dict]:
    """The kept verdict of each text (by its id); a text that was not judged yet has none. A text with a discouraged word is refused here, always."""
    if exempt(case_id):
        found = _passed(texts)
    else:
        saved = _saved(db, case_id, language)
        found = {t["id"]: saved[_hash(t["text"])] for t in texts if t["text"].strip() and _hash(t["text"]) in saved}
    return {**found, **_blocked(db, case_id, language, texts)}


async def judge(db: Session, case: Case, language: str, gen, texts: list[dict]) -> dict[str, dict]:
    """{id: {"ok", "why"}} for every text of `texts` ({id, kind, text}); the texts that were judged before are not asked again."""
    blocked = _blocked(db, case.id, language, texts)
    if exempt(case.id):
        return {**_passed(texts), **blocked}
    known = verdicts_of(db, case.id, language, texts)
    todo = [t for t in texts if t["id"] not in known and t["text"].strip()]
    if todo:
        payload = {"language": language, "story": story_of(db, case), "owner_direction": direction(case.id), "name_rule": title_rules.name_rule(db, case), "texts": [{"id": t["id"], "kind": t["kind"], "text": t["text"]} for t in todo]}
        with track_run(db, case.id, f"Theme Judge ({language})", input_summary=f"{len(todo)} texts") as run:
            data, res = await run_agent("texts_theme_judge", gen, json.dumps(payload, ensure_ascii=False))
            stamp_run(run, res, ai_config.agents["texts_theme_judge"].role)
        got = {str(v.get("id")): v for v in (data or {}).get("verdicts") or [] if isinstance(v, dict)}
        missing = [t["id"] for t in todo if t["id"] not in got or not isinstance(got[t["id"]].get("ok"), bool)]
        if missing:
            raise ThemeError(f"the theme judge gave no verdict for: {', '.join(missing)}")
        saved = _saved(db, case.id, language)
        for t in todo:
            saved[_hash(t["text"])] = {"ok": got[t["id"]]["ok"], "why": str(got[t["id"]].get("why") or "")[:300]}
            known[t["id"]] = saved[_hash(t["text"])]
        _keep(db, case.id, language, saved)
    return known


async def rewrite(db: Session, case: Case, language: str, gen, item: dict, reason: str, others: list[str], limits: dict) -> str:
    """One new text for an item the judge refused (not stored, not judged)."""
    payload = {"language": language, "kind": item["kind"], "story": story_of(db, case), "owner_direction": direction(case.id), "name_rule": title_rules.name_rule(db, case), "discouraged_words": title_rules.discouraged_words(language), "refused_text": item["text"], "reason": reason, "limits": limits, "other_texts": others}
    with track_run(db, case.id, f"Theme Writer ({language})", input_summary=item["label"]) as run:
        data, res = await run_agent("texts_theme_writer", gen, json.dumps(payload, ensure_ascii=False))
        stamp_run(run, res, ai_config.agents["texts_theme_writer"].role)
    raw = str((data or {}).get("text") or "")
    text = "\n\n".join(" ".join(p.split()) for p in raw.splitlines() if p.strip()) if item["kind"] == "description" else " ".join(raw.split())
    if not text:
        raise ThemeError(f"the theme writer gave no text for {item['label']}")
    return text
