"""A finished Short in the Publishing Studio. The Studio plays and publishes the case's short clips (`ShortClip`, C1 and C2 of each language; a film made before the two-Shorts rule has up to C5); the Shorts of `pipeline` are made as `RenderedShort`
files. Each finished Short becomes the newest version of the clip at its place in the film (C1 for the first, in the film's order), with the Short's own words and its video, so the Studio shows and
publishes exactly the file that was made. A clip the Short replaces keeps its older versions."""

from __future__ import annotations

import json
import subprocess

from sqlalchemy.orm import Session

from app.core.media_tools import ffprobe_bin
from app.db.models import DocumentaryJob, RenderedShort, ShortCandidate, ShortClip, ShortFormScript
from app.documentary import storage
from app.shortform import clips as C


def _seconds(path) -> float:
    out = subprocess.run([ffprobe_bin(), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True).stdout
    return round(float(out.strip()), 2)


def index_of(db: Session, job: DocumentaryJob, candidate: ShortCandidate) -> int:
    """The place of a Short among the Shorts of its film job (those with a render row; in the film's order): its clip key (C1 for the first)."""
    rows = (db.query(ShortCandidate).join(RenderedShort, RenderedShort.candidate_id == ShortCandidate.id)
            .filter(RenderedShort.film_job_id == job.id).distinct().order_by(ShortCandidate.source_start_seconds, ShortCandidate.id).all())
    keys = [row.id for row in rows]
    if candidate.id not in keys:
        raise RuntimeError(f"candidate {candidate.stable_key} is not one of the Shorts of film job {job.id}")
    return keys.index(candidate.id)


def sync(db: Session, render: RenderedShort, seconds: float | None = None) -> ShortClip | None:
    """The clip of this finished Short: a new version when the newest one does not already hold this video and these words; None when the Short is not finished. `seconds` is its length when known
    (else the file is measured)."""
    if render.status != "done" or not render.video_path or render.script_id is None:
        return None
    job, script, candidate = db.get(DocumentaryJob, render.film_job_id), db.get(ShortFormScript, render.script_id), db.get(ShortCandidate, render.candidate_id)
    key = f"C{index_of(db, job, candidate) + 1}"
    narration = " ".join(part for part in (script.hook, script.body, script.cta) if part)
    video = storage.resolve(render.video_path)
    media = {"video": {"path": render.video_path, "seconds": seconds if seconds is not None else _seconds(video), "bytes": video.stat().st_size, "rendered_short_id": render.id}}
    earlier = (db.query(ShortClip).filter(ShortClip.case_id == render.case_id, ShortClip.language == render.language, ShortClip.clip_key == key)
               .order_by(ShortClip.id.desc()).all())
    if earlier and json.loads(earlier[0].media_json or "{}").get("video", {}).get("rendered_short_id") == render.id and json.loads(earlier[0].script_json or "{}").get("narration") == narration:
        return earlier[0]
    newest = earlier[0] if earlier else None
    clip = C.with_estimate({"clip_key": key, "narration": narration, "hook": script.hook, "story": script.body, "avatar": script.cta, **C.parts_of(script.hook, script.body, script.cta)}, render.language)
    row = ShortClip(case_id=render.case_id, language=render.language, clip_key=key, kind=newest.kind if newest else ("master" if render.language == "en" else "native"),
                    story_version_id=newest.story_version_id if newest else None, master_clip_id=newest.master_clip_id if newest else None, version=len(earlier) + 1, status="valid",
                    script_json=json.dumps(clip, ensure_ascii=False), media_json=json.dumps(media), validation_json=json.dumps({"issues": [], "voiced_short": True}),
                    generation_model="voiced-short")
    db.add(row)
    db.commit()
    return row


def sync_case(db: Session, case_id: int) -> int:
    """The finished Shorts of the newest finished film of each language as clips (for Shorts made before the Studio read them); returns how many were synced."""
    current: dict[str, DocumentaryJob] = {}
    for job in db.query(DocumentaryJob).filter(DocumentaryJob.case_id == case_id, DocumentaryJob.status.in_(("completed", "completed_warnings"))).order_by(DocumentaryJob.id.desc()):
        for language in json.loads(job.languages_json or "[]"):
            current.setdefault(language, job)
    made = 0
    for language, job in current.items():
        for render in (db.query(RenderedShort).filter(RenderedShort.film_job_id == job.id, RenderedShort.language == language, RenderedShort.status == "done").order_by(RenderedShort.id)):
            made += sync(db, render) is not None
    return made
