"""The chapter list of every full film (owner order 2026-12-10): a code step after the render that makes sure the film has its YouTube chapters, from the film's real timeline.

`youtube_chapters` finds the times and checks YouTube's rules without a model call; the titles come from the chapter writer (agents/chapters.py), which picks the beats and titles them natively. A film
whose language has no chapter titles in the plan yet (the plan is made once per blueprint, and a language that adapts the English film joins it later) gets them from the writer here, in one
call, labelled as such. The result goes into the film's YouTube description and, through the publishing inputs, into the publication metadata. A full film without a valid list is reported (the `youtube_chapters:<lang>` stage of the film job is degraded with the reason), never
silently without chapters."""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.agents.chapters import ChapterWriter
from app.core.ai_config import ai_config
from app.db.models import Case, EditorialBlueprint, ProductionScript, StoryVersion, Video
from app.documentary import youtube_chapters as YT
from app.documentary.chapters import _loads, latest_chapter_plan
from app.documentary.openings import master_of
from app.lifecycle.videos import apply_metadata

log = logging.getLogger(__name__)

TASKS = frozenset({"chapters"})


def _blueprint(
    db: Session, video: Video
) -> tuple[ProductionScript | None, EditorialBlueprint | None]:
    ps = (
        db.get(ProductionScript, video.production_script_id) if video.production_script_id else None
    )
    return ps, (db.get(EditorialBlueprint, ps.blueprint_id) if ps and ps.blueprint_id else None)


async def write(db: Session, case: Case, video: Video, tasks: frozenset[str] | None = None) -> bool:
    """The chapter writer and auditor for the film's language, asked for `tasks` only (None: what the plan still lacks for the language; the cards stay as they are). False: the film has no blueprint
    to write on. A budget stop raises (`BudgetStopped`)."""
    ps, bp = _blueprint(db, video)
    if bp is None:
        return False
    spoken = db.get(StoryVersion, ps.story_version_id)
    await ChapterWriter().add_youtube_parts(
        db,
        case,
        bp,
        master_of(db, spoken),
        video.language,
        spoken,
        latest_chapter_plan(db, bp.id),
        tasks,
    )
    return True


async def ensure(db: Session, case: Case, video: Video) -> dict:
    """The film's chapter list: found from its timeline, its titles written when the plan has none for its language, then put into the film's YouTube metadata. {status, reason, chapters, written}."""
    row = YT.resolve(db, case, video)
    written = False
    if row.status == "no_plan" and ai_config.chapters.youtube.enabled:
        _, bp = _blueprint(db, video)
        plan_row = latest_chapter_plan(db, bp.id) if bp else None
        if video.language not in (
            _loads(plan_row.plan_json, {}).get("story_chapters") or {} if plan_row else {}
        ):
            written = await write(db, case, video, TASKS)
            row = YT.resolve(db, case, video)
    apply_metadata(db, case, video)
    db.commit()
    return {
        "status": row.status,
        "reason": row.reason,
        "chapters": len(_loads(row.chapters_json, {}).get("chapters", [])),
        "written": written,
    }
