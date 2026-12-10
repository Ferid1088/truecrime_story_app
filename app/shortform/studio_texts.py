"""The title of a Short in the Publishing Studio, written from the Short's own words. A Short that replaces a clip (`studio_clip.sync`) starts without a title, so every new Short gets one written the moment it
exists, to the title standard and to the code checks (`text_gate.refusal`), and a title that cannot be made is an error, never an old text left standing. The cover is the owner's: he hands it to the app."""

from __future__ import annotations

import asyncio
import json

from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.covers import text_gate as TG
from app.covers import text_writer as TW
from app.db.models import Case, ShortClip
from app.publishing import hook_titles as HT


class ShortTextsFailed(RuntimeError):
    """No title of the Short passed the code checks."""


def _said(clip: ShortClip) -> str:
    script = json.loads(clip.script_json or "{}")
    return " ".join(part for part in (script.get("hook"), script.get("story"), script.get("avatar")) if part)


async def _title(db: Session, case: Case, clip: ShortClip, gen) -> str:
    """The first title that passes the code checks; the writer is asked again (`text_writer.attempts` times) when it gave none or none passed. A case with the owner's own direction for its texts
    (`text_writer.case_directions`) has its title written by the text writer, which follows it, from what the Short says."""
    if TW.direction(case.id):
        return await _directed_title(db, case, clip, gen)
    reason = "the model gave no usable title"
    for _ in range(ai_config.covers_settings().text_writer.attempts):
        try:
            found = await HT.write(gen, db, case, clip.language, clip.clip_key)
        except ValueError as exc:
            reason = str(exc)
            continue
        order = [found["winner"], found["backup"], *range(len(found["candidates"]))]
        texts = [found["candidates"][i]["title"] for i in dict.fromkeys(order)]
        refusals = [TG.refusal(case, clip.language, "short_title", text) for text in texts]
        if any(r is None for r in refusals):
            return texts[refusals.index(None)]
        reason = f"none passes the code checks: {refusals[0]}"
    raise ShortTextsFailed(f"no title of {clip.language} {clip.clip_key} could be made: {reason}")


async def _directed_title(db: Session, case: Case, clip: ShortClip, gen) -> str:
    language, key = clip.language, clip.clip_key
    others = [t["text"] for t in TG.items(db, case, language) if t["kind"] == "short_title" and t["key"] != key and t["text"].strip()]
    item = {"kind": "short_title", "key": key, "label": f"Short {key[1:]} title", "text": _said(clip)}
    reason = f"there is no title for this Short yet; write one that fits exactly what this Short says: {_said(clip)}"
    for _ in range(ai_config.covers_settings().text_writer.attempts):
        text = await TW.rewrite(db, case, language, gen, item, reason, others, TG._limits("short_title"))
        if (reason := TG.refusal(case, language, "short_title", text)) is None:
            return text
    raise ShortTextsFailed(f"no title of {language} {key} could be made: {reason}")


async def write_async(db: Session, case: Case, clip: ShortClip, gen) -> dict:
    """Writes the title into the clip; returns {"title"}."""
    title = await _title(db, case, clip, gen)
    TG.edit(db, case, clip.language, "short_title", clip.clip_key, title)
    return {"title": title}


def ensure(db: Session, clip: ShortClip | None) -> dict | None:
    """Writes the texts of a Short that has none yet (a new clip version); None when there is nothing to do."""
    from app.providers.generation import get_generation_provider

    if clip is None or (json.loads(clip.script_json or "{}").get("package") or {}).get("title"):
        return None
    return asyncio.run(write_async(db, db.get(Case, clip.case_id), clip, get_generation_provider()))
