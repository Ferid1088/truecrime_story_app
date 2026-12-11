"""Isolated production worker for post-film Shorts.

The worker owns only ``short_candidates``, ``short_form_scripts``,
``rendered_shorts`` and the three Shorts artifact types.  It never changes a
DocumentaryJob's film outputs and every language/candidate is a failure
boundary of its own.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import os
import shutil
import tempfile
from collections import Counter
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.core.artifact_dependencies import ARTIFACT_DEPENDENCIES
from app.core.fingerprint import canonical_json
from app.db.base import SessionLocal
from app.db.models import (
    AppSetting,
    Artifact,
    Case,
    DocumentaryJob,
    EditLog,
    ProductionScript,
    RenderedShort,
    ShortCandidate,
    ShortFormConcept,
    ShortFormScript,
    ShortProductionJob,
    StoryVersion,
    Video,
)
from app.documentary import film_integrity as FI
from app.documentary import storage
from app.services.artifacts import ArtifactRegistry
from app.shortform import short_pictures as SP
from app.shortform import studio_clip, studio_texts
from app.shortform import turns as TU
from app.shortform import turns_media as TM
from app.shortform import voice_approval as VA
from app.shortform import voiced as V
from app.shortform.character.settings import settings as character_settings
from app.shortform.export import CAPTION_ALIGNMENT, build_export_package
from app.shortform.platform_packages import build_platform_packages
from app.utils import utc_now

log = logging.getLogger(__name__)
SHORT_QUEUE_LEASE_SECONDS = 120


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()


def _enabled(db: Session, case_id: int) -> bool:
    setting = db.get(AppSetting, f"shorts:enabled:{case_id}")
    if setting is None:
        return True
    try:
        return bool(json.loads(setting.value_json).get("enabled", True))
    except (TypeError, ValueError):
        return True


def _short_cost_cap(db: Session, case_id: int) -> float:
    setting = db.get(AppSetting, f"shorts:cost_cap:{case_id}")
    if setting is not None:
        try:
            value = json.loads(setting.value_json or "{}")
            configured = value.get("max_cost_usd", value.get("cost_cap_usd"))
            if configured is not None and float(configured) > 0:
                return float(configured)
        except (TypeError, ValueError, json.JSONDecodeError):
            pass
    return float(ai_config.short_form.production.max_cost_usd_per_case)


def set_enabled(db: Session, case_id: int, enabled: bool) -> None:
    setting = db.get(AppSetting, f"shorts:enabled:{case_id}")
    if setting is None:
        setting = AppSetting(key=f"shorts:enabled:{case_id}")
        db.add(setting)
    setting.value_json = _json({"enabled": enabled})
    setting.updated_at = utc_now()
    db.commit()


def _finished_films(db: Session, job: DocumentaryJob) -> list[Video]:
    return (db.query(Video).filter(Video.job_id == job.id, Video.state == "rendered")
            .order_by(Video.language, Video.id).all())


def _film_script(db: Session, film: Video | None) -> dict | None:
    row = db.get(ProductionScript, film.production_script_id) if film and film.production_script_id else None
    return json.loads(row.script_json or "{}") if row is not None else None


def film_window(script: dict | None, beat_ids: list[str]) -> tuple[float, float] | None:
    """The stretch of the finished film (its own seconds, host and logo included) a short from these
    beats is cut from: from the first beat's start, target_seconds long, inside the film."""
    if not script:
        return None
    beats = {b["beat_id"]: b for b in script.get("beats") or []}
    spans = [beats[b] for b in beat_ids if b in beats]
    if not spans:
        return None
    target = float(ai_config.short_form.production.target_seconds)
    duration = float(script.get("duration") or 0.0)
    start = min(b["start"] for b in spans)
    end = start + target
    if duration and end > duration:
        end = duration
        start = max(0.0, end - target)
    return round(start, 2), round(end, 2)


def window_cues(script: dict, start: float, end: float, max_chars: int = 42) -> list[dict]:
    """The film's own subtitle cues inside the window, times from the window's start, long lines split
    at word boundaries (the share of a cue's time follows the characters)."""
    out: list[dict] = []
    for cue in script.get("subtitles") or []:
        if cue["end"] <= start or cue["start"] >= end:
            continue
        lines: list[str] = []
        cur: list[str] = []
        for word in str(cue["text"]).split():
            if cur and len(" ".join(cur + [word])) > max_chars:
                lines.append(" ".join(cur))
                cur = []
            cur.append(word)
        if cur:
            lines.append(" ".join(cur))
        total = sum(len(x) for x in lines) or 1
        t = cue["start"]
        for line in lines:
            span = (cue["end"] - cue["start"]) * len(line) / total
            a, b = max(t, start) - start, min(t + span, end) - start
            t += span
            if b - a > 0.2:
                out.append({"start": round(a, 3), "end": round(b, 3), "text": line})
    return out


def _upsert_candidate(db: Session, job: DocumentaryJob, film: Video | None,
                      candidate: dict) -> ShortCandidate:
    script = _film_script(db, film)
    window = film_window(script, candidate.get("source_beat_ids") or [])
    if window and candidate.get("source_start_seconds") is None:
        from app.documentary.mvp.coverage import window_cards

        assert script is not None   # a window comes from the script
        cards, longest = window_cards(script, *window)
        candidate = {**candidate, "source_start_seconds": window[0], "source_end_seconds": window[1]}
        limit = ai_config.coverage.max_card_stretch_seconds
        if longest > limit:
            candidate = {**candidate, "status": "rejected", "rejection_reasons": [
                *candidate.get("rejection_reasons", []),
                f"its stretch of the film shows cards for {longest} s in a row (max {limit})"]}
    stable_key = str(candidate["id"])
    row = (db.query(ShortCandidate)
           .filter(ShortCandidate.film_job_id == job.id, ShortCandidate.stable_key == stable_key)
           .one_or_none())
    values = {
        "case_id": job.case_id, "film_job_id": job.id,
        "film_version_id": film.id if film else None, "stable_key": stable_key,
        "concept_type": candidate.get("concept_type", "MYSTERY_HOOK"),
        "source_beat_ids_json": _json(candidate.get("source_beat_ids", [])),
        "source_chapter_ids_json": _json(candidate.get("source_chapter_ids", [])),
        "source_start_seconds": candidate.get("source_start_seconds"),
        "source_end_seconds": candidate.get("source_end_seconds"),
        "hook": candidate.get("hook", ""), "cta": candidate.get("cta", ""),
        "gate_results_json": _json(candidate.get("gate_results", {})),
        "claims_json": _json(candidate.get("claims", [])),
        "selection_json": _json({"soft_scores": candidate.get("soft_scores", {}),
                                  "passed_hard_gates": candidate.get("passed_hard_gates", False), "turns": candidate.get("turns")}),
        "status": candidate.get("status", "generated"),
        "rejection_reason": "; ".join(candidate.get("rejection_reasons", [])) or None,
        "content_hash": _hash(candidate),
        "updated_at": utc_now(),
    }
    if row is None:
        row = ShortCandidate(**values)
        db.add(row)
    else:
        for key, value in values.items():
            setattr(row, key, value)
    db.flush()
    return row


def _register(db: Session, job: DocumentaryJob, artifact_type: str, *, language: str | None,
              short_id: str | None, inputs: dict, output_ref: str | None,
              output_hash: str | None) -> None:
    scope = {"job_id": job.id, "stage": artifact_type, "type": artifact_type,
             "language": language or "shared", **({"short_id": short_id} if short_id else {})}
    deps: list[str] = []
    for dep_type in ("final_render", "master_story", "short_moment_selection", "short_script_captions"):
        if dep_type not in ARTIFACT_DEPENDENCIES.get(artifact_type, []):
            continue
        q = db.query(Artifact).filter(Artifact.stage_job_id == job.id, Artifact.type == dep_type)
        if dep_type == "final_render" and language:
            q = q.filter(Artifact.language == language)
        elif dep_type != "final_render":
            q = q.filter(Artifact.language.is_(None))
        matches = q.order_by(Artifact.id.desc()).all()
        if dep_type == "final_render" and not language:
            deps.extend(dep.id for dep in matches)
        elif matches:
            deps.append(matches[0].id)
    ArtifactRegistry(db).register(
        artifact_type, scope, inputs, deps, output_ref,
        output_hash=output_hash, created_by="shorts_worker", case_id=job.case_id,
        language=language, stage_job_id=job.id)


def _set_stage(db: Session, job: DocumentaryJob, name: str, status: str,
               detail: dict | str | None = None) -> None:
    stages = json.loads(job.stages_json or "[]")
    row = next((item for item in stages if item.get("name") == name), None)
    if row is None:
        row = {"name": name, "status": "pending", "detail": None}
        stages.append(row)
    row["status"] = status
    row["detail"] = detail
    row["finished_at"] = utc_now().isoformat()
    job.stages_json = _json(stages)
    job.updated_at = utc_now()
    db.commit()


READY_STATUSES = ("ready", "approved", "complete", "completed")


def _spoken_version(db: Session, job: DocumentaryJob, language: str) -> StoryVersion | None:
    """The finished film's own spoken version for ``language``: the one told from the film's final version."""
    return (db.query(StoryVersion)
            .filter(StoryVersion.case_id == job.case_id, StoryVersion.language == language,
                    StoryVersion.kind == "spoken", StoryVersion.master_version_id == job.master_version_id,
                    StoryVersion.status.in_(READY_STATUSES))
            .order_by(StoryVersion.version.desc(), StoryVersion.id.desc()).first())


def _film_gate(db: Session, job: DocumentaryJob, language: str) -> tuple[dict[str, int], dict[str, int], dict[str, str]]:
    """What the film's own gate knows about its spoken version: (each withheld name -> the act that reveals it, each beat -> its act, the names as this language writes them)."""
    version = _spoken_version(db, job, language)
    if version is None:
        raise RuntimeError(f"the finished {language} film has no spoken version: its Shorts cannot be cut")
    struct = json.loads(version.narrative_structure or "{}")
    names, acts = FI.withheld(db, db.get(Case, job.case_id), struct)
    return names, acts, (struct.get("perspective") or {}).get("names") or {}


def _short_script(db: Session, job: DocumentaryJob, candidate: ShortCandidate, language: str, hook: str, body: str, cta: str, digest: str) -> ShortFormScript:
    """The words of a Short as the Studio and the covers read them: the words of the film's own takes and the narrator's closing line (nothing is written for a Short)."""
    prod = ai_config.short_form.production
    existing = (db.query(ShortFormScript)
                .filter(ShortFormScript.candidate_id == candidate.id, ShortFormScript.language == language)
                .order_by(ShortFormScript.id.desc()).first())
    audit_note = _json({"cut_from_film": True})
    if existing is None:
        concept = ShortFormConcept(case_id=job.case_id, concept_type=candidate.concept_type,
                                   source_beat_ids_json=candidate.source_beat_ids_json,
                                   evidence_ids_json=candidate.claims_json, claims_json=candidate.claims_json)
        db.add(concept)
        db.flush()
        existing = ShortFormScript(concept_id=concept.id, candidate_id=candidate.id, language=language, hook=hook, body=body, cta=cta, target_duration=prod.target_seconds,
                                   caption_text="", captions_json="[]", content_hash=digest, audit_json=audit_note, status="approved", approval_state="pending")
        db.add(existing)
    else:
        if VA.required(language) and existing.content_hash != digest:
            existing.approval_state = "pending"            # a Short whose words or sound changed needs the owner's voice approval again
        existing.hook, existing.body, existing.cta = hook, body, cta
        existing.caption_text, existing.captions_json = "", "[]"
        existing.content_hash, existing.status = digest, "approved"
        existing.audit_json = audit_note
    db.flush()
    return existing


def _cut_short(db: Session, job: DocumentaryJob, candidate: ShortCandidate, language: str, film: Video | None) -> tuple[ShortFormScript, dict, V.Voiced]:
    """One Short in one language: the turns of the chosen Short found in this language's film, its sound cut from the film's own audio and closed by the narrator's line to the full film and the channel,
    the film's subtitles of that stretch, the label of every person who speaks and the film's disclosure sentence. The film's gate (no withheld name before its act) is checked on everything shown."""
    script = _film_script(db, film)
    if script is None or not (script.get("audio") or {}).get("path"):
        raise RuntimeError(f"the finished {language} film has no production script with audio: its Shorts cannot be cut")
    names, acts, written = _film_gate(db, job, language)
    timeline = TU.film_timeline(script, language)
    spec = json.loads(candidate.selection_json or "{}").get("turns")
    if not spec:
        raise RuntimeError(f"candidate {candidate.stable_key} carries no turns to cut")
    turns = TU.window_of(timeline, spec, names, acts, written)
    start, end = TU.bounds(timeline, turns)
    source = storage.resolve(script["audio"]["path"])
    if source is None or not source.is_file():
        raise RuntimeError(f"the audio of the finished {language} film is missing: {script['audio']['path']}")
    closing, closing_line = TM.closing_voice(language)
    if problems := FI.text_issues(closing_line, 0, names, written):
        raise RuntimeError(f"the closing line names {problems}: it cannot be said before its act")
    out = V.folder(job.case_id, language) / f"short_{candidate.stable_key}_{_hash([turns[0].id, turns[-1].id, start, end, closing.name])[:12]}.m4a"
    seconds, closing_at = TM.cut_audio(source, start, end, closing, out)
    V.checked_length(seconds)
    cues = [*window_cues(script, start, end), *TM.closing_cues(closing_line, closing_at, seconds)]
    disclosure = {"start": 0.0, "end": character_settings().video.disclosure_seconds, "text": FI.disclosure(language)}
    voiced = V.Voiced(seconds=seconds, cues=cues, labels=[disclosure], speakers=TM.speaker_labels(script, start, end), audio=out)
    spoken = " ".join(t.text for t in turns)
    payload = {"candidate": candidate.id, "language": language, "turns": [t.id for t in turns], "start": round(start, 3), "end": round(end, 3), "closing": closing_line, "audio": out.name}
    hook = " ".join(turns[0].text.split()[:10])
    row = _short_script(db, job, candidate, language, hook, spoken, closing_line, _hash({"script": [hook, spoken, closing_line], "audio": out.name, "speakers": voiced.speakers}))
    row.caption_text, row.captions_json = " ".join(c["text"] for c in cues), _json(cues)
    db.flush()
    return row, payload, voiced


def _women_pictures(db: Session, job: DocumentaryJob, candidate: ShortCandidate, language: str, seconds: float) -> list[dict]:
    """The approved photographs with a woman's face that this Short shows (the ones the language's other Shorts show least first)."""
    used: Counter = Counter()
    for other in db.query(RenderedShort).filter(RenderedShort.film_job_id == job.id, RenderedShort.language == language, RenderedShort.candidate_id != candidate.id, RenderedShort.status == "done"):
        used.update(p["asset_id"] for p in json.loads(other.files_json or "{}").get("pictures") or [])
    count = max(2, math.ceil(seconds / ai_config.short_form.voiced.picture_seconds))
    return V.run_sync(SP.with_women(db, db.get(Case, job.case_id), count, used, ai_config.short_form.voiced.picture_min_count))


def _cues_for(db: Session, film: Video | None, candidate: ShortCandidate) -> list[dict] | None:
    """The film's real subtitle cues of the candidate's stretch (None: no stretch is known)."""
    script = _film_script(db, film)
    if script is None or candidate.source_start_seconds is None:
        return None
    start = float(candidate.source_start_seconds)
    return window_cues(script, start, start + float(ai_config.short_form.production.target_seconds)) or None


def _render_one(db: Session, job: DocumentaryJob, candidate: ShortCandidate,
                script: ShortFormScript, film: Video | None, voiced: V.Voiced, *, force: bool = False) -> RenderedShort:
    """The Short: the picture of the gripping stretch of the film (its own sound removed), the narrator's voice and the music bed, the subtitles of the spoken words burned in."""
    row = (db.query(RenderedShort)
           .filter(RenderedShort.candidate_id == candidate.id,
                   RenderedShort.language == script.language).one_or_none())
    if row is None:
        row = RenderedShort(case_id=job.case_id, candidate_id=candidate.id, film_job_id=job.id,
                            film_version_id=film.id if film else None, script_id=script.id,
                            language=script.language)
        db.add(row)
        db.flush()
    pictures = _women_pictures(db, job, candidate, script.language, voiced.seconds)
    render_input = {"candidate": candidate.content_hash, "script": script.content_hash,
                    "caption_text": script.caption_text, "audio": voiced.audio.name, "seconds": voiced.seconds,
                    "speakers": voiced.speakers, "labels": voiced.labels,
                    "pictures": [p["code"] for p in pictures],
                    "language": script.language, "config": ai_config.short_form.production.model_dump(),
                    "layout": {"caption_alignment": CAPTION_ALIGNMENT}}
    content_hash = _hash(render_input)
    if not force and row.status == "done" and row.content_hash == content_hash:
        return row
    run_root = storage.case_dir(job.case_id) / "shorts" / f"job_{job.id}"
    final_dir = run_root / script.language / candidate.stable_key / content_hash[:16]
    work_root = final_dir.parent
    work_root.mkdir(parents=True, exist_ok=True)
    for orphan in work_root.glob("short-*"):
        if orphan.is_dir():
            shutil.rmtree(orphan, ignore_errors=True)
    temp_dir = Path(tempfile.mkdtemp(prefix="short-", dir=str(work_root)))
    row.status, row.error, row.retry_count = "running", None, row.retry_count + 1
    db.commit()
    try:
        manifest = build_export_package(
            temp_dir, language=script.language, title=script.hook,
            narration=[script.hook, script.body, script.cta], audio_source=voiced.audio,
            duration_seconds=voiced.seconds,
            rights_status="cleared", rights_source=f"film:{film.id if film else job.id}",
            rights_human_signoff=True, pictures=pictures, cues=voiced.cues, labels=voiced.labels, speakers=voiced.speakers,
        )
        final_dir.parent.mkdir(parents=True, exist_ok=True)
        if final_dir.exists():
            shutil.rmtree(final_dir)
        os.replace(temp_dir, final_dir)
        platforms = build_platform_packages(final_dir, caption=script.caption_text, cta=script.cta,
                                            language=script.language)
        rel_files: dict[str, Any] = {key: storage.rel(final_dir / name) for key, name in {
            "video": manifest["video"], "cover": manifest["cover"],
            "captions": manifest["subtitles"], "manifest": "manifest.json"}.items()}
        row.script_id = script.id
        row.film_version_id = film.id if film else None
        row.status, row.approval_state = "done", "pending"
        row.caption_text, row.cta = script.caption_text, script.cta
        row.video_path, row.cover_path = rel_files["video"], rel_files["cover"]
        row.captions_path, row.manifest_path = rel_files["captions"], rel_files["manifest"]
        rel_files["pictures"] = [{k: p[k] for k in ("asset_id", "code", "faces", "female_faces", "box")} for p in pictures]
        rel_files["platforms"] = {p: storage.rel(final_dir / "platforms" / p / "package.json")
                                  for p in platforms}
        row.files_json, row.content_hash = _json(rel_files), content_hash
        row.gate_results_json = candidate.gate_results_json
        db.commit()
        _register(db, job, "short_render", language=script.language, short_id=candidate.stable_key,
                  inputs=render_input, output_ref=rel_files["video"], output_hash=content_hash)
        return row
    except Exception as exc:
        row.status, row.error = "failed", f"{type(exc).__name__}: {exc}"[:1000]
        db.commit()
        raise
    finally:
        if temp_dir.exists():
            shutil.rmtree(temp_dir, ignore_errors=True)


def _queue(db: Session, *, job: DocumentaryJob, stage: str, unique_key: str,
           candidate_id: int | None = None, rendered_short_id: int | None = None,
           language: str | None = None, input_hash: str | None = None) -> ShortProductionJob:
    row = db.query(ShortProductionJob).filter_by(unique_key=unique_key).one_or_none()
    if row is None:
        row = ShortProductionJob(unique_key=unique_key, case_id=job.case_id,
                                 film_job_id=job.id, candidate_id=candidate_id,
                                 rendered_short_id=rendered_short_id, language=language,
                                 stage=stage, input_hash=input_hash)
        db.add(row)
    elif row.status in ("failed", "skipped"):
        row.status, row.error = "queued", None
        row.worker_id, row.lease_until, row.heartbeat_at = None, None, None
    db.flush()
    return row


def enqueue_for_finished_job(db: Session, job_id: int, language: str | None = None) -> ShortProductionJob | None:
    """Persist the post-film selection task; this never runs work in-process."""
    job = db.get(DocumentaryJob, job_id)
    if job is None or job.status not in ("completed", "completed_warnings"):
        return None
    suffix = f":{language}" if language else ""
    row = _queue(db, job=job, stage="selection", unique_key=f"selection:{job.id}{suffix}", language=language)
    db.commit()
    return row


def claim_next_short_job(db: Session, worker_id: str, *, lease_seconds: float = SHORT_QUEUE_LEASE_SECONDS,
                         film_job_id: int | None = None) -> int | None:
    from app.services import case_control, english_hold

    if case_control.global_stop_active(db) or english_hold.holding(db):
        return None
    held = case_control.held_case_ids(db)
    now = utc_now()
    query = (db.query(ShortProductionJob.id)
             .filter(ShortProductionJob.status == "queued", ShortProductionJob.worker_id.is_(None)))
    if held:
        query = query.filter(ShortProductionJob.case_id.notin_(held))
    if film_job_id is not None:
        query = query.filter(ShortProductionJob.film_job_id == film_job_id)
    candidates = (query
                  .order_by(ShortProductionJob.id).limit(10).all())
    for (job_id,) in candidates:
        result = db.execute(update(ShortProductionJob).where(
            ShortProductionJob.id == job_id,
            ShortProductionJob.status == "queued",
            ShortProductionJob.worker_id.is_(None),
        ).values(status="running", worker_id=worker_id, attempts=ShortProductionJob.attempts + 1,
                 heartbeat_at=now, lease_until=now + timedelta(seconds=lease_seconds), updated_at=now))
        db.commit()
        if result.rowcount == 1:
            return job_id
    return None


def beat_short_jobs(db: Session, worker_id: str, *, lease_seconds: float = SHORT_QUEUE_LEASE_SECONDS) -> int:
    now = utc_now()
    result = db.execute(update(ShortProductionJob).where(
        ShortProductionJob.worker_id == worker_id, ShortProductionJob.status == "running",
    ).values(heartbeat_at=now, lease_until=now + timedelta(seconds=lease_seconds), updated_at=now))
    db.commit()
    return result.rowcount


def reap_short_jobs(db: Session, *, lease_seconds: float = SHORT_QUEUE_LEASE_SECONDS) -> list[int]:
    cutoff = utc_now() - timedelta(seconds=lease_seconds)
    stale = (db.query(ShortProductionJob)
             .filter(ShortProductionJob.status == "running",
                     ShortProductionJob.heartbeat_at < cutoff).all())
    ids = []
    for row in stale:
        row.status, row.worker_id, row.lease_until, row.heartbeat_at = "queued", None, None, None
        row.error = "worker lease expired; safely requeued"
        row.updated_at = utc_now()
        ids.append(row.id)
    db.commit()
    return ids


def _already_made_before_the_rule(db: Session, job: DocumentaryJob) -> bool:
    """A film whose Shorts were chosen before the two-Shorts rule (they have no turns): what it has is kept, nothing is chosen again."""
    rows = db.query(ShortCandidate).filter(ShortCandidate.film_job_id == job.id, ShortCandidate.status == "selected").all()
    return any(not (json.loads(r.selection_json or "{}").get("turns")) for r in rows)


def _english_films(db: Session, job: DocumentaryJob) -> list[Video]:
    """The English films of the case the Shorts can be chosen on, the job's own first, then the case's others, newest first (every language is its own film job, so the English film lives in the
    English job). A film already published is still that film: a language added later (Swedish) chooses its Shorts on it."""
    made = Video.state.in_(("rendered", "published"))
    films = db.query(Video).filter(Video.case_id == job.case_id, Video.language == "en", made).order_by(Video.id.desc()).all()
    return sorted(films, key=lambda film: film.job_id != job.id)


def _english_film(db: Session, job: DocumentaryJob) -> Video | None:
    films = _english_films(db, job)
    return films[0] if films else None


def _language_turns(db: Session, job: DocumentaryJob) -> set[str] | None:
    """The first-person turns the film of the job's own (non-English) language holds: the pair is chosen among runs that language can tell too. None for an English or a several-language job."""
    languages = json.loads(job.languages_json or "[]")
    if len(languages) != 1 or languages[0] == "en":
        return None
    film = db.query(Video).filter_by(job_id=job.id, language=languages[0]).order_by(Video.id.desc()).first()
    script = _film_script(db, film)
    return None if script is None else {t.id for t in TU.film_timeline(script, languages[0]).turns if t.kind == "character"}


def _choose_pair(db: Session, job: DocumentaryJob) -> list[TU.Pick]:
    """The two Shorts of the film, chosen on the English film (English is made first and the other languages follow it): the newest one that has first-person turns of people, since a
    narrator-only English film (an older version of the case) holds no Short."""
    first, available = None, _language_turns(db, job)
    for english in _english_films(db, job):
        script = _film_script(db, english)
        if script is None:
            continue
        timeline = TU.film_timeline(script, "en")
        names, acts, written = _film_gate(db, db.get(DocumentaryJob, english.job_id), "en")
        first = first or (timeline, names, acts, written)
        if timeline.has_speakers():
            return TU.choose(timeline, names, acts, written, available)
    if first is None:
        raise TU.NoPair("the English film is not rendered yet: the Shorts of every language are chosen on it")
    return TU.choose(*first, available)


def _prepare_for_job(db: Session, job: DocumentaryJob, language: str | None = None) -> dict:
    if job.status not in ("completed", "completed_warnings"):
        return {"status": "skipped", "reason": "long film is not finished"}
    if not _enabled(db, job.case_id):
        for lang in json.loads(job.languages_json or "[]"):
            _set_stage(db, job, f"short_script:{lang}", "skipped", {"reason": "shorts disabled for case"})
            _set_stage(db, job, f"short_render:{lang}", "skipped", {"reason": "shorts disabled for case"})
        _set_stage(db, job, "short_selection", "skipped", {"reason": "shorts disabled for case"})
        return {"status": "skipped", "reason": "shorts disabled for case"}
    films = _finished_films(db, job)
    if language is not None:
        films = [film for film in films if film.language == language]
    languages = [film.language for film in films if film.language in ai_config.short_form.production.languages]
    if not films or not languages:
        _set_stage(db, job, "short_selection", "skipped", {"reason": "no finished language film"})
        return {"status": "skipped", "reason": "no finished language film"}
    if _already_made_before_the_rule(db, job):
        _set_stage(db, job, "short_selection", "skipped", {"reason": "this film's Shorts were chosen before the two-Shorts rule; they are kept"})
        return {"status": "skipped", "reason": "this film's Shorts were chosen before the two-Shorts rule"}
    try:
        picks = _choose_pair(db, job)
    except (TU.NoPair, RuntimeError) as exc:
        _set_stage(db, job, "short_selection", "failed", {"reason": str(exc)})
        return {"status": "failed", "error": str(exc)}
    film_by_lang = {film.language: film for film in films}
    anchor = film_by_lang.get("en") or films[0]
    rows = [_upsert_candidate(db, job, anchor, {
        "id": p.key, "concept_type": "TURNS", "source_beat_ids": sorted({a.split(":")[0] for a in p.anchors}), "source_start_seconds": p.start, "source_end_seconds": p.end,
        "hook": p.opening, "cta": "", "gate_results": {"film_gate": {"passed": True}, "people": p.people, "flags": p.flags}, "claims": [], "soft_scores": p.scores,
        "passed_hard_gates": True, "turns": p.spec(), "status": "selected"}) for p in picks]
    db.commit()
    selection = [{"key": p.key, "turns": p.spec(), "start": p.start, "end": p.end, "total": p.total, "people": p.people, "flags": p.flags} for p in picks]
    _register(db, job, "short_moment_selection", language=None, short_id=None,
              inputs={"film_job_id": job.id, "film_ids": [f.id for f in films], "selection": selection, "config": ai_config.short_form.turns.model_dump()},
              output_ref=None, output_hash=_hash(selection))
    _set_stage(db, job, "short_selection", "done", {"candidate_ids": [row.id for row in rows], "selected": len(rows), "selection_hash": _hash(selection)})
    queue_ids = []
    for language in languages:
        _set_stage(db, job, f"short_script:{language}", "queued", None)
        _set_stage(db, job, f"short_render:{language}", "queued", None)
        for candidate in rows:
            render = (db.query(RenderedShort)
                      .filter_by(candidate_id=candidate.id, language=language).one_or_none())
            if render is None:
                render = RenderedShort(case_id=job.case_id, candidate_id=candidate.id,
                                       film_job_id=job.id, film_version_id=film_by_lang[language].id,
                                       language=language, status="queued")
                db.add(render)
                db.flush()
            queue = _queue(db, job=job, stage="script_render",
                           unique_key=f"render:{job.id}:{candidate.stable_key}:{language}",
                           candidate_id=candidate.id, rendered_short_id=render.id,
                           language=language, input_hash=candidate.content_hash)
            queue_ids.append(queue.id)
    db.commit()
    return {"status": "queued", "candidates": len(rows), "selected": len(rows),
            "queue_ids": queue_ids, "renders": 0, "errors": {}}


def _process_short_job(db: Session, queue: ShortProductionJob) -> dict:
    job = db.get(DocumentaryJob, queue.film_job_id)
    candidate = db.get(ShortCandidate, queue.candidate_id) if queue.candidate_id else None
    if job is None or candidate is None or queue.language is None:
        raise RuntimeError("short queue item is missing its production input")
    film = (db.query(Video).filter_by(job_id=job.id, language=queue.language, state="rendered")
            .order_by(Video.id.desc()).first())
    render = db.get(RenderedShort, queue.rendered_short_id) if queue.rendered_short_id else None
    if render is None:
        render = (db.query(RenderedShort).filter_by(candidate_id=candidate.id, language=queue.language)
                  .one_or_none())
    if render is None:
        raise RuntimeError("short queue item has no rendered-short row")
    try:
        script, script_payload, voiced = _cut_short(db, job, candidate, queue.language, film)
    except Exception as exc:
        render.status, render.error = "failed", f"{type(exc).__name__}: {exc}"[:1000]
        queue.status, queue.error = render.status, render.error
        db.commit()
        _refresh_language_stage(db, job, queue.language)
        return {"status": render.status, "error": render.error}
    _register(db, job, "short_script_captions", language=queue.language,
              short_id=candidate.stable_key, inputs=script_payload,
              output_ref=None, output_hash=script.content_hash)
    if VA.required(queue.language) and script.approval_state != "approved":
        VA.park(db, queue, script, voiced)
        _refresh_language_stage(db, job, queue.language)
        return {"status": VA.WAITING}
    studio_texts.ensure(db, studio_clip.sync(db, _render_one(db, job, candidate, script, film, voiced), voiced.seconds))
    queue.rendered_short_id = render.id
    queue.output_hash = render.content_hash
    queue.status, queue.error = "done", None
    db.commit()
    _refresh_language_stage(db, job, queue.language)
    _set_stage(db, job, f"short_script:{queue.language}:{candidate.stable_key}", "done",
               {"candidate_id": candidate.id})
    _set_stage(db, job, f"short_render:{queue.language}:{candidate.stable_key}", "done",
               {"rendered_short_id": render.id, "isolated": True})
    return {"status": "done", "rendered_short_id": render.id}


def _refresh_language_stage(db: Session, job: DocumentaryJob, language: str) -> None:
    rows = (db.query(ShortProductionJob)
            .filter(ShortProductionJob.film_job_id == job.id,
                    ShortProductionJob.language == language,
                    ShortProductionJob.stage == "script_render").all())
    if not rows:
        return
    statuses = {row.status for row in rows}
    status = ("failed" if "failed" in statuses else
              "skipped" if "skipped" in statuses else
              "done" if statuses == {"done"} else "running")
    detail = {"queue_items": len(rows), "done": sum(row.status == "done" for row in rows),
              "failed": sum(row.status == "failed" for row in rows),
              "skipped": sum(row.status == "skipped" for row in rows), "isolated": True}
    _set_stage(db, job, f"short_script:{language}", status, detail)
    _set_stage(db, job, f"short_render:{language}", status, detail)


def produce_for_job(db: Session, job: DocumentaryJob) -> dict:
    """Synchronous composition entry point used by unit tests and operators.

    Production uses the durable queue; this helper runs the same steps in order.
    """
    result = _prepare_for_job(db, job)
    if result.get("status") != "queued":
        return result
    errors: dict[str, str] = {}
    rendered = 0
    for queue_id in result.get("queue_ids", []):
        queue = db.get(ShortProductionJob, queue_id)
        if queue is None:
            continue
        queue.status, queue.worker_id = "running", "direct"
        queue.attempts += 1
        db.commit()
        try:
            outcome = _process_short_job(db, queue)
            if outcome["status"] == "done":
                rendered += 1
            elif outcome.get("error"):
                errors[f"{queue.language}:{queue.candidate_id}"] = outcome["error"]
        except Exception as exc:
            _settle_failure(queue, exc)
            db.commit()
            errors[f"{queue.language}:{queue.candidate_id}"] = queue.error
    return {**result, "status": "completed", "renders": rendered, "errors": errors}


def _settle_failure(queue: ShortProductionJob, exc: Exception) -> None:
    """A Short whose title or cover text cannot pass the code checks is skipped by that gate (the run goes on without it); any other error fails the item."""
    gate = isinstance(exc, studio_texts.ShortTextsFailed)
    queue.status = "skipped" if gate else "failed"
    queue.error = (str(exc) if gate else f"{type(exc).__name__}: {exc}")[:1000]


def run_short_queue_job(queue_id: int, session_factory=SessionLocal) -> dict:
    db = session_factory()
    try:
        queue = db.get(ShortProductionJob, queue_id)
        if queue is None:
            return {"status": "skipped", "reason": "short queue item missing"}
        job = db.get(DocumentaryJob, queue.film_job_id)
        if job is None or job.status not in ("completed", "completed_warnings"):
            queue.status, queue.error = "skipped", "long film is not finished"
            db.commit()
            return {"status": "skipped", "reason": "long film is not finished"}
        if queue.stage == "selection":
            result = _prepare_for_job(db, job, language=queue.language)
            queue.status = "done" if result.get("status") == "queued" else result.get("status", "skipped")
            queue.error = result.get("error")
            queue.output_hash = _hash(result)
            db.commit()
            return result
        return _process_short_job(db, queue)
    except Exception as exc:
        log.exception("shorts queue item %s failed", queue_id)
        if 'queue' in locals() and queue is not None:
            _settle_failure(queue, exc)
            db.commit()
        return {"status": queue.status if 'queue' in locals() and queue is not None else "failed", "error": f"{type(exc).__name__}: {exc}"}
    finally:
        db.close()


def launch_for_finished_job(job_id: int):
    """Compatibility wrapper: enqueue only; it never starts an asyncio task."""
    db = SessionLocal()
    try:
        return enqueue_for_finished_job(db, job_id)
    finally:
        db.close()


def run_one(db: Session, rendered_id: int, *, force: bool = True) -> RenderedShort:
    row = db.get(RenderedShort, rendered_id)
    if row is None:
        raise ValueError("rendered short not found")
    job = db.get(DocumentaryJob, row.film_job_id)
    candidate = db.get(ShortCandidate, row.candidate_id)
    film = db.get(Video, row.film_version_id) if row.film_version_id else None
    if job is None or candidate is None:
        raise ValueError("short render is missing production inputs")
    script, _, voiced = _cut_short(db, job, candidate, row.language, film)
    return _render_one(db, job, candidate, script, film, voiced, force=force)


def _update_scoped_stage(db: Session, edit: EditLog) -> dict:
    payload = json.loads(edit.scope_preview_json or "{}")
    job = db.get(DocumentaryJob, int(payload["job_id"]))
    if job is None:
        raise ValueError("short stage job not found")
    artifact_rows = [db.get(Artifact, artifact_id)
                     for artifact_id in payload.get("artifact_ids", [])]
    render_ids: list[int] = []
    for artifact in artifact_rows:
        if artifact is None or artifact.type != "short_render":
            continue
        scope = json.loads(artifact.scope_json or "{}")
        candidate = (db.query(ShortCandidate)
                     .filter(ShortCandidate.film_job_id == job.id,
                             ShortCandidate.stable_key == scope.get("short_id"))
                     .one_or_none())
        if candidate is None:
            continue
        render = (db.query(RenderedShort)
                  .filter(RenderedShort.candidate_id == candidate.id,
                          RenderedShort.language == artifact.language).one_or_none())
        if render is not None:
            render_ids.append(render.id)
    changed: list[str] = []
    for rendered_id in render_ids:
        run_one(db, rendered_id, force=True)
        changed.append(str(rendered_id))
    stages = json.loads(job.stages_json or "[]")
    target_names = set(payload.get("stage_names", []))
    for stage in stages:
        if stage.get("name") in target_names:
            stage["status"] = "done"
            stage["detail"] = {"rendered_short_ids": changed, "isolated": True}
    job.stages_json = _json(stages)
    db.commit()
    result = json.loads(edit.result_json or "{}")
    result.update({"status": "completed", "executed_artifact_ids": payload.get("artifact_ids", []),
                   "executed_stage_names": sorted(target_names), "changed_outside_scope": []})
    edit.result_json = _json(result)
    edit.status = "completed"
    db.commit()
    return result


async def _run_stage_control(preview_id: int) -> None:
    db = SessionLocal()
    try:
        edit = db.get(EditLog, preview_id)
        if edit is not None:
            _update_scoped_stage(db, edit)
    except Exception as exc:
        edit = db.get(EditLog, preview_id)
        if edit is not None:
            result = json.loads(edit.result_json or "{}")
            result.update({"status": "failed", "error": f"{type(exc).__name__}: {exc}"})
            edit.result_json, edit.status = _json(result), "failed"
            db.commit()
    finally:
        db.close()


def launch_stage_control(preview_id: int) -> None:
    asyncio.create_task(_run_stage_control(preview_id), name=f"short-stage:{preview_id}")
