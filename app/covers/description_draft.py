"""The YouTube description the owner reviews with the titles and cover texts (English first; the other languages adapt the released English one). It is the film's narrative part: the hook paragraph and
the paragraphs after it; chapters, hashtags and the channel line are added by `youtube_description.assemble`. The draft is kept per case and language; a film's description uses it instead of the chapter plan's."""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.db.models import AppSetting
from app.utils import utc_now


def _key(case_id: int, language: str) -> str:
    return f"texts:description:{case_id}:{language}"


def get(db: Session, case_id: int, language: str) -> str:
    row = db.get(AppSetting, _key(case_id, language))
    return json.loads(row.value_json).get("text", "") if row is not None else ""


def put(db: Session, case_id: int, language: str, text: str) -> None:
    row = db.get(AppSetting, _key(case_id, language)) or AppSetting(key=_key(case_id, language))
    row.value_json, row.updated_at = json.dumps({"text": text}, ensure_ascii=False), utc_now()
    db.add(row)
