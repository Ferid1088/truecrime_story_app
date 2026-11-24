"""The hook of each Short of a film: written by the same director that writes the film's own hook (the opening director), a different one for every Short. The English hooks of a case
are made once and kept; a Short of any language takes the hook at its place in the film's order and writes it again in its own language (see `pipeline._write_script`)."""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.agents.opening import OpeningWriter
from app.core.ai_config import ai_config
from app.db.models import AppSetting, Case, DocumentaryJob, FilmOpening, RenderedShort, ShortCandidate
from app.utils import utc_now
from app.documentary.pipeline.opening import _blueprint_of, english_version
from app.shortform.agents import _sync


class HooksError(RuntimeError):
    pass


def _key(case_id: int, story_version_id: int) -> str:
    return f"shorts:hooks:{case_id}:{story_version_id}"


def _film_hook(db: Session, case_id: int, story_version_id: int) -> str | None:
    row = (db.query(FilmOpening).filter(FilmOpening.case_id == case_id, FilmOpening.language == "en", FilmOpening.kind == "master", FilmOpening.story_version_id == story_version_id)
           .order_by(FilmOpening.id.desc()).first())
    return json.loads(row.opening_json or "{}").get("hook") if row is not None else None


def english_hooks(db: Session, case: Case, writer: OpeningWriter | None = None) -> list[str]:
    """The case's English Short hooks (`short_form.voiced.hook_count` of them), made by the opening director on the first call and kept for the later ones."""
    version = english_version(db, case.id)
    if version is None:
        raise HooksError(f"case {case.id} has no English story to write Short hooks from")
    row = db.get(AppSetting, _key(case.id, version.id))
    if row is not None:
        return json.loads(row.value_json)["hooks"]
    cfg = ai_config.short_form.voiced
    taken = [h for h in [_film_hook(db, case.id, version.id)] if h]
    made = _sync((writer or OpeningWriter()).short_hooks(db, case, version, taken, cfg.hook_count, cfg.hook_max_words, _blueprint_of(db, version)))
    hooks = [h["text"] for h in made]
    db.add(AppSetting(key=_key(case.id, version.id), value_json=json.dumps({"hooks": hooks, "kinds": [h["kind"] for h in made]}, ensure_ascii=False), updated_at=utc_now()))
    db.commit()
    return hooks


def hook_at(db: Session, case: Case, index: int) -> str:
    """The English hook of the Short at `index` in its film's order (every Short of a film has a different one)."""
    hooks = english_hooks(db, case)
    if index >= len(hooks):
        raise HooksError(f"Short {index + 1} of case {case.id} has no hook of its own: only {len(hooks)} were written")
    return hooks[index]


def index_of(db: Session, job: DocumentaryJob, candidate: ShortCandidate) -> int:
    """The place of a Short among the Shorts of its film job (those with a render row; in the film's order): the hook it gets."""
    rows = (db.query(ShortCandidate).join(RenderedShort, RenderedShort.candidate_id == ShortCandidate.id)
            .filter(RenderedShort.film_job_id == job.id).distinct().order_by(ShortCandidate.source_start_seconds, ShortCandidate.id).all())
    keys = [row.id for row in rows]
    if candidate.id not in keys:
        raise RuntimeError(f"candidate {candidate.stable_key} is not one of the Shorts of film job {job.id}")
    return keys.index(candidate.id)
