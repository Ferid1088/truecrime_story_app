"""The Publishing Studio API: the plan of a case and language, the edits and approvals of its publications, and their routing links. Nothing here uploads or publishes."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.base import get_db
from app.db.models import Case, RoutingLink
from app.publishing import manual
from app.publishing.connections import connection_table
from app.publishing.registry import PublicationRegistry, PublishingRefused

router = APIRouter(tags=["publishing"])


class PlanBody(BaseModel):
    start_date: date | None = None
    reset_schedule: bool = False
    revise: list[str] = []                     # Short keys that are already published and have a new clip: each gets a new publication (the next revision)


class EditBody(BaseModel):
    caption: str | None = None
    scheduled_local: str | None = None
    clear_schedule: bool = False
    visibility: str | None = None
    metadata: dict | None = None


class RoutingBody(BaseModel):
    status: str
    evidence_note: str | None = None


class PublishNowBody(BaseModel):
    platform: str                              # youtube, facebook or instagram
    kind: str                                  # film or short
    asset_key: str


def _refuse(exc: PublishingRefused) -> HTTPException:
    """409 with the message and, one by one, the reasons (the Studio shows each on its own line)."""
    return HTTPException(status_code=409, detail={"message": str(exc), "reasons": exc.reasons})


def _case(db: Session, case_id: int) -> Case:
    case = db.get(Case, case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found")
    return case


@router.get("/api/publishing/connections")
def connections(db: Session = Depends(get_db)):
    """Every language and platform with its account and connection state (no call to Google or Meta; the per-platform tests make those)."""
    return {"connections": connection_table(db)}


@router.get("/api/cases/{case_id}/publishing/{language}")
def studio(case_id: int, language: str, db: Session = Depends(get_db)):
    _case(db, case_id)
    return PublicationRegistry(db).snapshot(case_id, language)


@router.post("/api/cases/{case_id}/publishing/{language}/leave-out")
def leave_out(case_id: int, language: str, body: LeaveOutBody, db: Session = Depends(get_db)):
    _case(db, case_id)
    return {"voided": PublicationRegistry(db).leave_out(case_id, language, body.asset_keys)}


@router.get("/api/cases/{case_id}/publishing-overview")
def overview(case_id: int, db: Session = Depends(get_db)):
    _case(db, case_id)
    return {"publications": PublicationRegistry(db).overview(case_id)}


@router.post("/api/cases/{case_id}/publishing/{language}/publish-now", status_code=202)
def publish_now(case_id: int, language: str, body: PublishNowBody, background: BackgroundTasks, db: Session = Depends(get_db)):
    """The owner's click: publish this film or Short on this platform now. The checks run here (a refusal is 409 with each reason and is kept for the button); the upload runs in the background."""
    _case(db, case_id)
    try:
        pub = manual.prepare(db, case_id, language, body.platform, body.kind, body.asset_key)
    except PublishingRefused as exc:
        manual.refused(db, case_id, language, body.platform, body.kind, body.asset_key, exc)
        raise _refuse(exc) from exc
    background.add_task(manual.run, pub.id)
    return {"publication_id": pub.id, "status": "started"}


@router.post("/api/cases/{case_id}/publishing/{language}/plan")
def make_plan(case_id: int, language: str, body: PlanBody, db: Session = Depends(get_db)):
    _case(db, case_id)
    registry = PublicationRegistry(db)
    try:
        registry.plan(case_id, language, start_date=body.start_date, reset_schedule=body.reset_schedule, revise=frozenset(body.revise))
    except PublishingRefused as exc:
        raise _refuse(exc) from exc
    return registry.snapshot(case_id, language)


class LeaveOutBody(BaseModel):
    asset_keys: list[str]


class HookTitlesBody(BaseModel):
    clip_keys: list[str]
    apply: bool = False                        # write each winner into its Short (a reviewed language still waits for the owner's release)


@router.post("/api/cases/{case_id}/publishing/{language}/hook-titles")
async def hook_titles(case_id: int, language: str, body: HookTitlesBody, db: Session = Depends(get_db)):
    """Hook titles for the given Shorts, written to the title standard: three candidates, a winner and a backup each (one GPT-6 request per Short, booked to the case)."""
    from app.covers import text_gate as TG
    from app.providers.generation import get_generation_provider
    from app.publishing import hook_titles as HT

    case, out = _case(db, case_id), {}
    for key in body.clip_keys:
        try:
            out[key] = await HT.write(get_generation_provider(), db, case, language, key)
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if body.apply:
            TG.edit(db, case, language, "short_title", key, out[key]["candidates"][out[key]["winner"]]["title"])
    return {"language": language, "applied": body.apply, "titles": out}


@router.post("/api/cases/{case_id}/publishing/{language}/prepare-files")
def prepare_files(case_id: int, language: str, db: Session = Depends(get_db)):
    """Make the delivery copy of every Short of the language, each opening with its approved reel cover (the same for every language; nothing is made twice), then plan again so the
    publications send those files. Every published file also gets a named copy (the film's title words, the Short's, what it is, the channel and the language: publishing/filenames.py). Uploads and
    publishes nothing."""
    from app.publishing import filenames
    from app.shortform.delivery import prepare_shorts

    case = _case(db, case_id)
    registry = PublicationRegistry(db)
    try:
        files = prepare_shorts(db, case_id, language)
        registry.plan(case_id, language)
    except PublishingRefused as exc:
        raise _refuse(exc) from exc
    return {"files": files, "named_files": filenames.name_all(db, case, language, registry), **registry.snapshot(case_id, language)}


def _act(db: Session, publication_id: int, action: str):
    registry = PublicationRegistry(db)
    try:
        pub = getattr(registry, action)(publication_id)
    except PublishingRefused as exc:
        raise _refuse(exc) from exc
    return registry.view(pub)


@router.patch("/api/publications/{publication_id}")
def edit_publication(publication_id: int, body: EditBody, db: Session = Depends(get_db)):
    registry = PublicationRegistry(db)
    try:
        before = registry.text_state(registry.get(publication_id))
        pub = registry.update(publication_id, caption=body.caption, scheduled_local=body.scheduled_local, clear_schedule=body.clear_schedule, visibility=body.visibility,
                                 metadata=body.metadata)
        propagation = registry.propagate_correction(pub.id, before)
    except PublishingRefused as exc:
        raise _refuse(exc) from exc
    return {**registry.view(pub), "propagation": propagation}


@router.post("/api/publications/{publication_id}/content-approval")
def approve_content(publication_id: int, db: Session = Depends(get_db)):
    return _act(db, publication_id, "approve_content")


@router.post("/api/publications/{publication_id}/publication-approval")
def approve_publication(publication_id: int, db: Session = Depends(get_db)):
    return _act(db, publication_id, "approve_publication")


@router.post("/api/publications/{publication_id}/revoke")
def revoke_approval(publication_id: int, db: Session = Depends(get_db)):
    return _act(db, publication_id, "revoke")


@router.post("/api/publications/{publication_id}/schedule")
def schedule_publication(publication_id: int, db: Session = Depends(get_db)):
    return _act(db, publication_id, "schedule")


@router.patch("/api/routing-links/{link_id}")
def edit_routing_link(link_id: int, body: RoutingBody, db: Session = Depends(get_db)):
    registry = PublicationRegistry(db)
    try:
        link = registry.update_routing(link_id, status=body.status, evidence_note=body.evidence_note)
    except PublishingRefused as exc:
        raise _refuse(exc) from exc
    row = db.get(RoutingLink, link.id)
    return registry.view(registry.get(row.publication_id))
