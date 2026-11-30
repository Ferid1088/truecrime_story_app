from __future__ import annotations

import hashlib
import json
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.ai_config import ShortFormPlatformConfig
from app.core.files import serve as serve_file
from app.db.base import get_db
from app.db.models import (
    AppSetting,
    Case,
    DocumentaryJob,
    EditLog,
    EditorialBlueprint,
    RenderedShort,
    ShortCandidate,
    ShortFormScript,
    ShortFormPublishingPlan,
    ShortProductionJob,
    Video,
)
from app.documentary import storage
from app.lifecycle import case_archive
from app.shortform import pipeline
from app.shortform.director import ShortFormDirectorAgent, candidate_table
from app.shortform.metrics import concept_type_comparison
from app.shortform import pack as creative_pack
from app.shortform import release_plan
from app.shortform import voice_approval as VA
from app.utils import utc_now

router = APIRouter(tags=["short-form"])


class PublishedBody(BaseModel):
    published: bool


class ShortFormSettingsPatch(BaseModel):
    distribution: dict[str, ShortFormPlatformConfig]
    language_mode: str = "episode"
    shorts_enabled: bool | None = None
    cost_cap_usd: float | None = None


@router.get("/api/short-form/settings")
def short_form_settings():
    from app.core.ai_config import ai_config

    return ai_config.short_form.model_dump(mode="json") | {
        "candidate_count": ai_config.short_form.candidate_count()
    }


@router.get("/api/short-form/metrics")
def short_form_metrics(case_id: int | None = None, db: Session = Depends(get_db)):
    if case_id is None:
        return {"case_id": None, "comparison_basis": "concept_type", "metric_rows": 0,
                "comparisons": [], "attribution_status": "unavailable"}
    return concept_type_comparison(db, case_id)


@router.patch("/api/short-form/settings")
def update_short_form_settings(payload: ShortFormSettingsPatch):
    from app.core.ai_config import ai_config

    cfg = ai_config.short_form.model_copy(update={
        "distribution": payload.distribution,
    })
    # Pydantic validates the copied model only when explicitly revalidated.
    cfg = type(ai_config.short_form).model_validate(cfg.model_dump())
    return cfg.model_dump(mode="json") | {
        "candidate_count": cfg.candidate_count(),
        "language_mode": payload.language_mode,
        "level": "episode_override",
    }


class ShortFormAction(BaseModel):
    action: str
    prompt: str | None = None
    edit: dict = {}


class CreateShortsRequest(BaseModel):
    film_job_id: int | None = None
    language: str | None = None


class SaveReleasePlanRequest(BaseModel):
    included_candidate_ids: list[int]
    start_date: date | None = None


def _candidate_hash(row: ShortCandidate) -> str:
    return hashlib.sha256(json.dumps({
        "id": row.id, "status": row.status, "approval_state": row.approval_state,
        "hook": row.hook, "cta": row.cta, "content_hash": row.content_hash,
    }, sort_keys=True).encode()).hexdigest()


def _render_payload(db: Session, row: RenderedShort) -> dict:
    return {
        "id": row.id, "candidate_id": row.candidate_id, "language": row.language,
        "status": row.status, "approval_state": row.approval_state,
        "caption_text": row.caption_text, "cta": row.cta,
        "video_url": f"/api/short-form/files/{row.id}/video" if row.video_path else None,
        "cover_url": f"/api/short-form/files/{row.id}/cover" if row.cover_path else None,
        "captions_url": f"/api/short-form/files/{row.id}/captions" if row.captions_path else None,
        "manifest_url": f"/api/short-form/files/{row.id}/manifest" if row.manifest_path else None,
        "content_hash": row.content_hash, "gate_results": json.loads(row.gate_results_json or "{}"),
        "error": row.error, "film_job_id": row.film_job_id,
        "render_source": "real" if row.video_path else "pending",
        "published": row.published_at is not None,
    }


def _candidate_payload(row: ShortCandidate) -> dict:
    return {
        "id": row.id, "stable_key": row.stable_key, "concept_type": row.concept_type,
        "source_beat_ids": json.loads(row.source_beat_ids_json or "[]"),
        "source_chapter_ids": json.loads(row.source_chapter_ids_json or "[]"),
        "source_start_seconds": row.source_start_seconds, "source_end_seconds": row.source_end_seconds,
        "hook": row.hook, "cta": row.cta, "status": row.status,
        "approval_state": row.approval_state, "rejection_reason": row.rejection_reason,
        "gate_results": json.loads(row.gate_results_json or "{}"),
        "selection": json.loads(row.selection_json or "{}"), "content_hash": row.content_hash,
    }


@router.get("/api/short-form/workspace")
def short_form_workspace(case_id: int | None = None, db: Session = Depends(get_db)):
    query = db.query(DocumentaryJob).filter(DocumentaryJob.status.in_(("completed", "completed_warnings")))
    if case_id is not None:
        query = query.filter(DocumentaryJob.case_id == case_id)
    finished = query.order_by(DocumentaryJob.id.desc()).all()
    job = finished[0] if finished else None
    from app.core.ai_config import ai_config
    base = {"defaults": ai_config.short_form.production.model_dump(mode="json"),
            "shorts_enabled": True}
    if job is None:
        return {**base, "case": None, "candidates": [], "renders": [], "languages": []}
    # a film job makes one language: the Shorts of the case are those of the newest finished film of each of its languages
    current: dict[str, DocumentaryJob] = {}
    for row in finished:
        if row.case_id != job.case_id:
            continue
        for language in json.loads(row.languages_json or "[]"):
            current.setdefault(language, row)
    job_ids = sorted({row.id for row in current.values()} | {job.id})
    setting = db.get(AppSetting, f"shorts:enabled:{job.case_id}")
    enabled = True if setting is None else bool(json.loads(setting.value_json or "{}").get("enabled", True))
    candidates = db.query(ShortCandidate).filter(ShortCandidate.film_job_id.in_(job_ids)).order_by(ShortCandidate.id).all()
    renders = [r for r in db.query(RenderedShort).filter(RenderedShort.film_job_id.in_(job_ids)).order_by(RenderedShort.language, RenderedShort.id).all()
               if r.language is None or current.get(r.language) is None or r.film_job_id == current[r.language].id]
    films = [f for f in db.query(Video).filter(Video.job_id.in_(job_ids), Video.state == "rendered").order_by(Video.language).all()
             if current.get(f.language) is None or f.job_id == current[f.language].id]
    case = db.get(__import__("app.db.models", fromlist=["Case"]).Case, job.case_id)
    return {**base, "shorts_enabled": enabled,
            "case": {"id": job.case_id, "title": case.canonical_title if case else "", "job_id": job.id,
                     "film_status": job.status},
            "languages": sorted({film.language for film in films}),
            "candidates": [_candidate_payload(row) for row in candidates],
            "renders": [_render_payload(db, row) for row in renders]}


@router.get("/api/short-form/cases")
def short_form_cases(db: Session = Depends(get_db)):
    """One row per case with a finished film: its name, when it was produced and how many of
    its shorts are published. A case is archived here once all of them are."""
    jobs = db.query(DocumentaryJob).filter(
        DocumentaryJob.status.in_(("completed", "completed_warnings"))
    ).order_by(DocumentaryJob.id.desc()).all()
    latest: dict[int, DocumentaryJob] = {}
    for job in jobs:
        latest.setdefault(job.case_id, job)
    rows = []
    for case_id, job in latest.items():
        case = db.get(Case, case_id)
        if case is None:
            continue
        progress = case_archive.shorts_progress(db, case_id)
        rows.append({"id": case_id, "title": case.canonical_title,
                     "produced_at": job.completed_at or job.created_at,
                     "shorts": progress.total, "published": progress.published,
                     "archived": progress.complete})
    return sorted(rows, key=lambda row: row["produced_at"], reverse=True)


@router.post("/api/short-form/renders/{render_id}/published")
def set_render_published(render_id: int, body: PublishedBody, db: Session = Depends(get_db)):
    short = db.get(RenderedShort, render_id)
    if short is None:
        raise HTTPException(status_code=404, detail="Rendered short not found")
    case_archive.set_published(db, short, body.published)
    progress = case_archive.shorts_progress(db, short.case_id)
    return {"id": short.id, "published": short.published_at is not None,
            "case_shorts": progress.total, "case_published": progress.published,
            "case_archived": progress.complete}


@router.get("/api/short-form/{case_id}/workspace")
def short_form_case_workspace(case_id: int, db: Session = Depends(get_db)):
    return short_form_workspace(case_id, db)


@router.post("/api/short-form/{case_id}/create")
def create_shorts(case_id: int, payload: CreateShortsRequest | None = None,
                  db: Session = Depends(get_db)):
    """Manually enqueue Shorts selection for one completed film."""
    if db.get(Case, case_id) is None:
        raise HTTPException(status_code=404, detail="Case not found")
    film_job_id = payload.film_job_id if payload else None
    query = db.query(DocumentaryJob).filter(
        DocumentaryJob.case_id == case_id,
        DocumentaryJob.status.in_(("completed", "completed_warnings")),
    )
    if film_job_id is not None:
        query = query.filter(DocumentaryJob.id == film_job_id)
    job = query.order_by(DocumentaryJob.id.desc()).first()
    if job is None:
        raise HTTPException(status_code=409, detail="No completed film is available for Shorts")
    if payload and payload.language:
        finished_languages = {
            film.language for film in db.query(Video).filter(
                Video.job_id == job.id, Video.state == "rendered").all()
        }
        if payload.language not in finished_languages:
            raise HTTPException(status_code=409, detail="That language film is not finished")
    queue = pipeline.enqueue_for_finished_job(
        db, job.id, language=payload.language if payload else None
    )
    if queue is None:
        raise HTTPException(status_code=409, detail="Film is not finished")
    return {"queue_id": queue.id, "film_job_id": job.id, "status": queue.status}


@router.get("/api/short-form/{case_id}/release-plan")
def get_release_plan(case_id: int, db: Session = Depends(get_db)):
    if db.get(Case, case_id) is None:
        raise HTTPException(status_code=404, detail="Case not found")
    try:
        preview = release_plan.build_release_document(db, case_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    stored = release_plan.latest_plan(db, case_id, preview["film_job_id"])
    if (stored is not None and stored.source_episode_id == preview["film_job_id"]
            and stored.status in {"draft", "approved"}
            and json.loads(stored.plan_json or "{}").get("film_job_ids", [preview["film_job_id"]])
            == preview.get("film_job_ids", [preview["film_job_id"]])):
        return release_plan.serialize_plan(stored)
    return {"id": None, "status": "preview", "document": preview, "created_at": None}


@router.post("/api/short-form/{case_id}/release-plan")
def save_release_plan(case_id: int, payload: SaveReleasePlanRequest,
                      db: Session = Depends(get_db)):
    if db.get(Case, case_id) is None:
        raise HTTPException(status_code=404, detail="Case not found")
    try:
        document = release_plan.build_release_document(
            db, case_id, included_candidate_ids=set(payload.included_candidate_ids),
            start_date=payload.start_date,
        )
        stored = release_plan.store_draft(db, case_id, document)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return release_plan.serialize_plan(stored)


@router.post("/api/short-form/{case_id}/release-plan/{plan_id}/approve")
def approve_release_plan(case_id: int, plan_id: int, db: Session = Depends(get_db)):
    row = db.get(ShortFormPublishingPlan, plan_id)
    if row is None or row.case_id != case_id:
        raise HTTPException(status_code=404, detail="Release plan not found")
    if row.status not in {"draft", "approved"}:
        raise HTTPException(status_code=409, detail="This release plan is no longer editable")
    document = json.loads(row.plan_json or "{}")
    if not document.get("slots"):
        raise HTTPException(status_code=409, detail="The release plan has no publication slots")
    review_language = document.get("review_language", "en")
    for candidate in document.get("candidates", []):
        if not candidate.get("included"):
            continue
        reviewed = next((item for item in candidate.get("languages", [])
                         if item.get("language") == review_language), None)
        if (reviewed is None or reviewed.get("render_status") != "done"
                or reviewed.get("approval_state") != "approved"):
            raise HTTPException(
                status_code=409,
                detail=f"Approve the {review_language} render for every selected short first",
            )
    row.status = "approved"
    db.commit()
    db.refresh(row)
    result = release_plan.serialize_plan(row)
    result["publish_ready"] = bool(
        document.get("can_publish") and document.get("publisher_status") == "ready"
    )
    result["publish_note"] = (
        "Publisher integration is not implemented yet; this records approval only."
    )
    return result


@router.get("/api/short-form/{case_id}/queue")
def short_form_queue(case_id: int, db: Session = Depends(get_db)):
    if db.get(Case, case_id) is None:
        raise HTTPException(status_code=404, detail="Case not found")
    rows = db.query(ShortProductionJob).filter(
        ShortProductionJob.case_id == case_id,
    ).order_by(ShortProductionJob.id.desc()).limit(100).all()
    return [{
        "id": row.id, "film_job_id": row.film_job_id, "language": row.language,
        "stage": row.stage, "status": row.status, "attempts": row.attempts,
        "error": row.error, "provider_cost_usd": row.provider_cost_usd,
        "created_at": row.created_at, "updated_at": row.updated_at,
    } for row in rows]


@router.get("/api/short-form/{case_id}/voice-approval")
def short_voices_waiting(case_id: int, language: str | None = None, db: Session = Depends(get_db)):
    """The Shorts that are written and voiced and wait for the owner's approval of the voice before they are filmed."""
    return VA.waiting(db, case_id, language)


@router.get("/api/short-form/voice-approval/{queue_id}/audio")
def short_voice_audio(queue_id: int, db: Session = Depends(get_db)):
    queue = db.get(ShortProductionJob, queue_id)
    path = VA.audio_path(db, queue) if queue is not None else None
    if path is None or not path.exists():
        raise HTTPException(status_code=404, detail="Audio not found")
    return serve_file(path, media_type="audio/mp4")


class ShortWordsIn(BaseModel):
    hook: str
    body: str


@router.post("/api/short-form/{case_id}/voice-approval/{queue_id}/edit")
def edit_short_words(case_id: int, queue_id: int, payload: ShortWordsIn, db: Session = Depends(get_db)):
    """The owner's corrected words: voiced exactly as written, then waiting for the approval of the voice."""
    queue = db.get(ShortProductionJob, queue_id)
    if queue is None or queue.case_id != case_id:
        raise HTTPException(status_code=404, detail="Shorts queue item not found")
    try:
        VA.edit(db, queue, payload.hook, payload.body)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"id": queue.id, "status": queue.status, "language": queue.language}


@router.post("/api/short-form/{case_id}/voice-approval/{queue_id}/{decision}")
def decide_short_voice(case_id: int, queue_id: int, decision: str, db: Session = Depends(get_db)):
    """`approve`: the Short is filmed from this script and voice. `rewrite`: it is written and voiced again, then waits again."""
    queue = db.get(ShortProductionJob, queue_id)
    if queue is None or queue.case_id != case_id or decision not in ("approve", "rewrite"):
        raise HTTPException(status_code=404, detail="Shorts queue item not found")
    try:
        VA.decide(db, queue, decision == "approve")
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"id": queue.id, "status": queue.status, "language": queue.language}


@router.post("/api/short-form/{case_id}/queue/{queue_id}/retry")
def retry_short_form_queue(case_id: int, queue_id: int, db: Session = Depends(get_db)):
    row = db.get(ShortProductionJob, queue_id)
    if row is None or row.case_id != case_id:
        raise HTTPException(status_code=404, detail="Shorts queue item not found")
    if row.status not in ("failed", "skipped"):
        raise HTTPException(status_code=409, detail="Only failed or skipped Shorts jobs can be retried")
    row.status, row.error = "queued", None
    row.worker_id, row.lease_until, row.heartbeat_at = None, None, None
    row.updated_at = utc_now()
    db.commit()
    return {"id": row.id, "status": row.status, "language": row.language}


@router.patch("/api/short-form/{case_id}/settings")
def update_case_short_form_settings(case_id: int, payload: ShortFormSettingsPatch, db: Session = Depends(get_db)):
    if payload.shorts_enabled is not None:
        pipeline.set_enabled(db, case_id, payload.shorts_enabled)
    if payload.cost_cap_usd is not None:
        if payload.cost_cap_usd <= 0:
            raise HTTPException(status_code=400, detail="cost_cap_usd must be positive")
        setting = db.get(AppSetting, f"shorts:cost_cap:{case_id}")
        if setting is None:
            setting = AppSetting(key=f"shorts:cost_cap:{case_id}")
            db.add(setting)
        setting.value_json = json.dumps({"max_cost_usd": payload.cost_cap_usd})
        setting.updated_at = utc_now()
        db.commit()
    return {
        "case_id": case_id,
        "shorts_enabled": payload.shorts_enabled if payload.shorts_enabled is not None else pipeline._enabled(db, case_id),
        "cost_cap_usd": pipeline._short_cost_cap(db, case_id),
    }


@router.post("/api/short-form/{case_id}/candidates/{candidate_id}/preview")
def preview_candidate_action(case_id: int, candidate_id: int, payload: ShortFormAction, db: Session = Depends(get_db)):
    row = db.get(ShortCandidate, candidate_id)
    if row is None or row.case_id != case_id:
        raise HTTPException(status_code=404, detail="Short candidate not found")
    if payload.action not in {"approve", "edit", "regenerate", "reject"}:
        raise HTTPException(status_code=400, detail="Unknown candidate action")
    preview = {"case_id": case_id, "action": payload.action, "target_type": "candidate",
               "target_id": row.id, "edit": payload.edit, "prompt": payload.prompt,
               "scope": [{"id": row.id, "type": "short_candidate", "language": None, "will_change": True}],
               "bound_hashes": {str(row.id): _candidate_hash(row)}}
    edit = EditLog(actor="api", scope_type="short_form", scope_id=str(row.id),
                   instruction_text=payload.prompt, intent_json=json.dumps({"action": payload.action}),
                   scope_preview_json=json.dumps(preview, ensure_ascii=False, sort_keys=True), status="previewed")
    db.add(edit)
    db.flush()
    preview["preview_id"] = edit.id
    edit.scope_preview_json = json.dumps(preview, ensure_ascii=False, sort_keys=True)
    db.commit()
    return preview


@router.post("/api/short-form/{case_id}/renders/{render_id}/preview")
def preview_render_action(case_id: int, render_id: int, payload: ShortFormAction, db: Session = Depends(get_db)):
    row = db.get(RenderedShort, render_id)
    if row is None or row.case_id != case_id:
        raise HTTPException(status_code=404, detail="Rendered short not found")
    if payload.action not in {"approve", "reject", "edit"}:
        raise HTTPException(status_code=400, detail="Unknown render action")
    preview = {"case_id": case_id, "action": payload.action, "target_type": "render",
               "target_id": row.id, "edit": payload.edit, "prompt": payload.prompt,
               "scope": [{"id": row.id, "type": "rendered_short", "language": row.language, "will_change": True}],
               "bound_hashes": {str(row.id): row.content_hash}}
    edit = EditLog(actor="api", scope_type="short_form", scope_id=str(row.id),
                   instruction_text=payload.prompt, intent_json=json.dumps({"action": payload.action}),
                   scope_preview_json=json.dumps(preview, ensure_ascii=False, sort_keys=True), status="previewed")
    db.add(edit)
    db.flush()
    preview["preview_id"] = edit.id
    edit.scope_preview_json = json.dumps(preview, ensure_ascii=False, sort_keys=True)
    db.commit()
    return preview


@router.post("/api/short-form/{case_id}/operations/{preview_id}/apply")
async def apply_short_form_action(case_id: int, preview_id: int, db: Session = Depends(get_db)):
    edit = db.get(EditLog, preview_id)
    if edit is None or edit.status != "previewed" or edit.scope_type != "short_form":
        raise HTTPException(status_code=404, detail="Short-form preview not found")
    preview = json.loads(edit.scope_preview_json or "{}")
    if int(preview.get("case_id", -1)) != case_id:
        raise HTTPException(status_code=409, detail="Preview does not belong to case")
    target_id = int(preview["target_id"])
    action = preview["action"]
    if preview["target_type"] == "candidate":
        row = db.get(ShortCandidate, target_id)
        if row is None or _candidate_hash(row) != preview["bound_hashes"].get(str(target_id)):
            raise HTTPException(status_code=409, detail="Inputs changed since preview")
        if action == "approve":
            row.approval_state = "approved"
        elif action == "reject":
            row.approval_state, row.status = "rejected", "rejected"
        elif action == "edit":
            for field in ("hook", "cta"):
                if isinstance(preview.get("edit", {}).get(field), str):
                    setattr(row, field, preview["edit"][field])
            row.content_hash = _candidate_hash(row)
        elif action == "regenerate":
            row.status, row.approval_state = "selected", "pending"
        db.commit()
        if action == "regenerate":
            for render in db.query(RenderedShort).filter(RenderedShort.candidate_id == row.id).all():
                pipeline.run_one(db, render.id, force=True)
    else:
        row = db.get(RenderedShort, target_id)
        if row is None or row.content_hash != preview["bound_hashes"].get(str(target_id)):
            raise HTTPException(status_code=409, detail="Inputs changed since preview")
        if action == "approve":
            row.approval_state = "approved"
        elif action == "reject":
            row.approval_state = "rejected"
        elif action == "edit":
            script = db.get(ShortFormScript, row.script_id)
            if script is None:
                raise HTTPException(status_code=409, detail="Short script is missing")
            edit_values = preview.get("edit") or {}
            if isinstance(edit_values.get("caption"), str):
                script.caption_text = edit_values["caption"]
            if isinstance(edit_values.get("cta"), str):
                script.cta = edit_values["cta"]
            cues = json.loads(script.captions_json or "[]")
            if isinstance(edit_values.get("caption"), str) and cues:
                cues[0]["text"] = edit_values["caption"][:42]
            if isinstance(edit_values.get("cta"), str) and cues:
                cues[-1]["text"] = edit_values["cta"][:42]
            script.captions_json = json.dumps(cues, ensure_ascii=False)
            script.content_hash = hashlib.sha256(json.dumps({
                "hook": script.hook, "body": script.body, "cta": script.cta,
                "caption_text": script.caption_text, "captions": script.captions_json,
                "language": script.language,
            }, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
            db.commit()
            pipeline.run_one(db, row.id, force=True)
        db.commit()
    edit.status = "completed"
    edit.result_json = json.dumps({"status": "completed", "target_id": target_id, "changed_outside_scope": []})
    db.commit()
    return {"preview_id": preview_id, "status": "completed", "target_id": target_id}


@router.get("/api/short-form/{case_id}/operations/{preview_id}")
def short_form_operation(case_id: int, preview_id: int, db: Session = Depends(get_db)):
    edit = db.get(EditLog, preview_id)
    if edit is None:
        raise HTTPException(status_code=404, detail="Preview not found")
    payload = json.loads(edit.scope_preview_json or "{}")
    if int(payload.get("case_id", -1)) != case_id:
        raise HTTPException(status_code=404, detail="Preview not found")
    return {"preview_id": preview_id, "status": edit.status, "preview": payload,
            "result": json.loads(edit.result_json or "{}")}


@router.get("/api/short-form/files/{render_id}/{kind}")
def short_form_file(render_id: int, kind: str, db: Session = Depends(get_db)):
    row = db.get(RenderedShort, render_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Rendered short not found")
    path = {"video": row.video_path, "cover": row.cover_path, "captions": row.captions_path,
            "manifest": row.manifest_path}.get(kind)
    media = {"video": "video/mp4", "cover": "image/png", "captions": "text/plain",
             "manifest": "application/json"}.get(kind)
    if path is None or media is None:
        raise HTTPException(status_code=404, detail="File not found")
    return serve_file(storage.resolve(path), media)


@router.get("/api/short-form/blueprints/{blueprint_id}/candidates")
def short_form_candidates(blueprint_id: int, db: Session = Depends(get_db)):
    row = db.get(EditorialBlueprint, blueprint_id)
    if not row:
        raise HTTPException(status_code=404, detail="Blueprint not found")
    try:
        candidates = ShortFormDirectorAgent().generate_for_blueprint_row(db, row)
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "blueprint_id": blueprint_id,
        "count": len(candidates),
        "candidates": candidates,
        "table": candidate_table(candidates),
    }


@router.post("/api/cases/{case_id}/creative-pack")
async def creative_pack_make(case_id: int, store: bool = True, db: Session = Depends(get_db)):
    """The creative pack of the case: ONE GPT-6 request writes every title, cover text and Short narration for all languages and ONE GPT-Luna request rewrites it all (none of the two when the input
    is unchanged and cached); deterministic checks follow. Unless `store=false` the pack is stored as proposals (new versions: nothing approved, voiced or the owner's is replaced). The answer carries
    the tokens and the cost of each request. It makes no speech or picture and publishes nothing."""
    from app.db.models import StoryVersion
    from app.providers.generation import get_generation_provider
    from app.services.tracking import track_run

    case = db.get(Case, case_id)
    if case is None:
        raise HTTPException(404, "Case not found")
    version = db.query(StoryVersion).filter(StoryVersion.case_id == case_id, StoryVersion.language == "en").order_by(StoryVersion.id.desc()).first()
    if version is None:
        raise HTTPException(409, "The case has no English story yet: the pack is made from the approved English master story")
    result = await creative_pack.generate(get_generation_provider(), creative_pack.story_of(db, case, version), case_key=str(case_id), ledger=lambda label: track_run(db, case_id, label))
    return {**result, "stored": creative_pack.store(db, case, version, result) if store else None}
