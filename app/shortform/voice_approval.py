"""The owner's approval of the voice of a Short before the Short is filmed (owner decision 2026-11-26: the Persian Shorts). The Short is written and voiced, then waits ("awaiting_voice") with its mixed
audio; the approval is kept on its script (`approval_state`), the Short is filmed from exactly that script and the voice made again from the same text is not paid for twice. A Short written again needs a new approval."""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.db.models import ShortCandidate, ShortFormScript, ShortProductionJob
from app.documentary import storage

WAITING = "awaiting_voice"
EDITED = "edited"          # the owner wrote the words: they are voiced as they are, then wait for the approval of the voice


def required(language: str | None) -> bool:
    return language in ai_config.short_form.production.voice_approval_languages


def script_of(db: Session, queue: ShortProductionJob) -> ShortFormScript | None:
    return (db.query(ShortFormScript).filter(ShortFormScript.candidate_id == queue.candidate_id, ShortFormScript.language == queue.language)
            .order_by(ShortFormScript.id.desc()).first())


def held_script(db: Session, candidate: ShortCandidate, language: str) -> ShortFormScript | None:
    """The script the owner approved (filmed as it is) or wrote (voiced as it is) for this Short, when its language asks for the approval."""
    if not required(language):
        return None
    row = (db.query(ShortFormScript).filter(ShortFormScript.candidate_id == candidate.id, ShortFormScript.language == language)
           .order_by(ShortFormScript.id.desc()).first())
    return row if row is not None and row.approval_state in ("approved", EDITED) else None


def park(db: Session, queue: ShortProductionJob, script: ShortFormScript, voiced) -> None:
    """The Short waits for the owner with its voiced audio; nothing is filmed."""
    audit = json.loads(script.audit_json or "{}")
    audit["voice_audio"], audit["voice_seconds"] = storage.rel(voiced.audio), voiced.seconds
    script.audit_json, script.approval_state = json.dumps(audit), "pending"
    queue.status, queue.error = WAITING, None
    queue.worker_id, queue.lease_until, queue.heartbeat_at = None, None, None
    db.commit()


def waiting(db: Session, case_id: int, language: str | None = None) -> list[dict]:
    rows = db.query(ShortProductionJob).filter(ShortProductionJob.case_id == case_id, ShortProductionJob.status.in_([WAITING, "failed"]))
    if language:
        rows = rows.filter(ShortProductionJob.language == language)
    out = []
    for queue in rows.order_by(ShortProductionJob.id).all():
        script, candidate = script_of(db, queue), db.get(ShortCandidate, queue.candidate_id)
        if script is None or candidate is None or (queue.status == "failed" and script.approval_state != EDITED):
            continue                  # a failed Short is shown only when the words are the owner's own and could not be voiced: he corrects them
        audit = json.loads(script.audit_json or "{}")
        out.append({"queue_id": queue.id, "language": queue.language, "clip_key": candidate.stable_key, "hook": script.hook, "body": script.body, "cta": script.cta,
                    "seconds": audit.get("voice_seconds"), "error": queue.error if queue.status == "failed" else None, "audio": f"/api/short-form/voice-approval/{queue.id}/audio" if audit.get("voice_audio") and queue.status == WAITING else None})
    return out


def audio_path(db: Session, queue: ShortProductionJob):
    script = script_of(db, queue)
    return storage.resolve(json.loads(script.audit_json or "{}").get("voice_audio")) if script is not None else None


def decide(db: Session, queue: ShortProductionJob, approve: bool) -> None:
    """Approved: the Short is filmed from this script. Not approved: it is written and voiced again."""
    if queue.status != WAITING:
        raise ValueError("this Short is not waiting for a voice approval")
    script = script_of(db, queue)
    script.approval_state = "approved" if approve else "pending"
    queue.status, queue.error = "queued", None
    db.commit()


def edit(db: Session, queue: ShortProductionJob, hook: str, body: str) -> None:
    """The owner's own words for the Short: they are voiced exactly as written, and the voice waits for the approval again."""
    if queue.status not in (WAITING, "failed"):
        raise ValueError("this Short is not waiting for the owner")
    hook, body = hook.strip(), body.strip()
    if not hook or not body:
        raise ValueError("the hook and the body of a Short cannot be empty")
    script = script_of(db, queue)
    script.hook, script.body, script.caption_text, script.captions_json = hook, body, "", "[]"
    script.approval_state = EDITED
    queue.status, queue.error = "queued", None
    queue.worker_id, queue.lease_until, queue.heartbeat_at = None, None, None
    db.commit()
