"""The title and the cover text of a Short in the Publishing Studio, written from the Short's own words. A Short that replaces a clip (`studio_clip.sync`) starts without a title, and the cover text of its
place is the one of the clip it replaced; so every new Short gets both written the moment it exists, to the title standard and to the owner's theme rule (the erotic, sexual or betrayal side of the case),
and a text that cannot be made is an error, never an old text left standing. An approved cover or one the owner wrote is not replaced: it is reported."""

from __future__ import annotations

import asyncio
import json
import logging

from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.covers import compose as COV
from app.covers import proposals as P
from app.covers import text_gate as TG
from app.covers import theme_gate as TH
from app.db.models import Case, CoverProposal, ShortClip
from app.publishing import hook_titles as HT

log = logging.getLogger(__name__)


class ShortTextsFailed(RuntimeError):
    """No title or cover text of the Short passed the theme rule."""


def _said(clip: ShortClip) -> str:
    script = json.loads(clip.script_json or "{}")
    return " ".join(part for part in (script.get("hook"), script.get("story"), script.get("avatar")) if part)


async def _title(db: Session, case: Case, clip: ShortClip, gen) -> str:
    """The first title that passes the theme rule; the writer is asked again (`theme_gate.attempts` times) when it gave none or none passed. A case with the owner's own direction for its texts
    (`theme_gate.case_directions`) has its title written by the theme writer, which follows it, from what the Short says."""
    if TH.direction(case.id):
        return await _directed_title(db, case, clip, gen)
    reason = "the model gave no usable title"
    for _ in range(ai_config.covers_settings().theme_gate.attempts):
        try:
            found = await HT.write(gen, db, case, clip.language, clip.clip_key)
        except ValueError as exc:
            reason = str(exc)
            continue
        order = [found["winner"], found["backup"], *range(len(found["candidates"]))]
        texts = [found["candidates"][i]["title"] for i in dict.fromkeys(order)]
        verdicts = await TH.judge(db, case, clip.language, gen, [{"id": f"t{i}", "kind": "short_title", "text": text} for i, text in enumerate(texts)])
        for i, text in enumerate(texts):
            if verdicts[f"t{i}"]["ok"]:
                return text
        reason = f"none is about the erotic, sexual or betrayal side of the case: {verdicts['t0']['why']}"
    raise ShortTextsFailed(f"no title of {clip.language} {clip.clip_key} could be made: {reason}")


async def _directed_title(db: Session, case: Case, clip: ShortClip, gen) -> str:
    language, key = clip.language, clip.clip_key
    others = [t["text"] for t in TG.items(db, case, language) if t["kind"] == "short_title" and t["key"] != key and t["text"].strip()]
    item = {"kind": "short_title", "key": key, "label": f"Short {key[1:]} title", "text": _said(clip)}
    reason = f"there is no title for this Short yet; write one that fits exactly what this Short says: {_said(clip)}"
    for _ in range(ai_config.covers_settings().theme_gate.attempts):
        text = await TH.rewrite(db, case, language, gen, item, reason, others, TG._limits("short_title"))
        verdict = (await TH.judge(db, case, language, gen, [{"id": key, "kind": "short_title", "text": text}]))[key]
        if verdict["ok"]:
            return text
        reason = verdict["why"]
    raise ShortTextsFailed(f"no title of {language} {key} could be made: {reason}")


async def _cover(db: Session, case: Case, clip: ShortClip, gen) -> str:
    key, language = clip.clip_key, clip.language
    others = [t["text"] for t in TG.items(db, case, language) if t["kind"] == "cover_text" and t["key"] != key and t["text"].strip()]
    item = {"kind": "cover_text", "key": key, "label": f"Short {key[1:]} cover text", "text": _said(clip)}
    reason = f"there is no cover text for this Short yet; write one that fits exactly what this Short says: {_said(clip)}"
    for _ in range(ai_config.covers_settings().theme_gate.attempts):
        text = await TH.rewrite(db, case, language, gen, item, reason, others, TG._limits("cover_text"))
        if problems := COV.title_issues(text):
            reason = problems[0]
            continue
        verdict = (await TH.judge(db, case, language, gen, [{"id": f"{key}", "kind": "cover_text", "text": text}]))[key]
        if verdict["ok"]:
            return text
        reason = verdict["why"]
    raise ShortTextsFailed(f"no cover text of {language} {key} passed the theme rule: {reason}")


async def write_async(db: Session, case: Case, clip: ShortClip, gen) -> dict:
    """Writes the title into the clip and the cover text as a new open proposal; returns {"title", "cover_text", "cover_kept"}."""
    title, cover = await _title(db, case, clip, gen), await _cover(db, case, clip, gen)
    TG.edit(db, case, clip.language, "short_title", clip.clip_key, title)
    earlier = P.current(db, case.id, clip.language).get(clip.clip_key)
    kept = earlier is not None and (earlier.status == "approved" or earlier.source == "owner")
    if kept:
        log.warning("the cover %s/%s is approved or the owner's and keeps its text; the new Short's cover text is %r", clip.language, clip.clip_key, cover)
    else:
        db.add(CoverProposal(case_id=case.id, language=clip.language, cover_key=clip.clip_key, kind="short", version=(earlier.version + 1) if earlier else 1, source="agent", status="open", title=cover,
                             scene_prompt="", reason="written from the new Short",
                             validation_json=json.dumps({"issues": [], "format": "9:16"})))
        db.commit()
    return {"title": title, "cover_text": cover, "cover_kept": kept}


def ensure(db: Session, clip: ShortClip | None) -> dict | None:
    """Writes the texts of a Short that has none yet (a new clip version); None when there is nothing to do."""
    from app.providers.generation import get_generation_provider

    if clip is None or (json.loads(clip.script_json or "{}").get("package") or {}).get("title"):
        return None
    return asyncio.run(write_async(db, db.get(Case, clip.case_id), clip, get_generation_provider()))
