"""The status list of an Autopilot2 case: what exists in the database for each phase of the owner's flow (config autopilot2.phases). Nothing is stored here; every phase is read from the case's story, sources, picture plan,
spoken text and the autopilot run that drives it."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.autopilot import production as PR
from app.autopilot import state as S
from app.autopilot.runner import FILM_ACTIVE, source_spoken_ready
from app.autopilot2.sources import owner_source_count
from app.core.ai_config import ai_config
from app.db.models import AutopilotRun, Case, DocumentaryJob
from app.documentary.mvp import visual_gate as VG
from app.services.owner_story import owner_story_of

DONE, RUNNING, WAITING, PENDING = "done", "running", "waiting", "pending"


class CasePhases:
    def __init__(self, db: Session, case: Case):
        self.db, self.case = db, case
        self.run: AutopilotRun | None = PR.latest_run(db, case)

    def _english_film_active(self) -> bool:
        if self.run is None:
            return False
        job_id = S.film_job_ids(self.run).get(ai_config.language_pipeline.draft_language)
        job = self.db.get(DocumentaryJob, job_id) if job_id else None
        return job is not None and job.status in FILM_ACTIVE

    def _run_step(self, name: str) -> tuple[str, str | None]:
        if self.run is None:
            return PENDING, "Starts with the run."
        return S.step_status(self.run, name), S.step_detail(self.run, name)

    def _story(self) -> tuple[str, str | None]:
        saved = owner_story_of(self.db, self.case.id) is not None
        return (DONE, "Your story is the case's approved English final.") if saved else (PENDING, "No story saved.")

    def _sources(self) -> tuple[str, str | None]:
        count = owner_source_count(self.db, self.case.id)
        return DONE, (f"{count} of your links saved; the app also searches by itself." if count else "No links given; the app searches by itself.")

    def _visual_research(self) -> tuple[str, str | None]:
        state = VG.status(self.db, self.case.id)["state"]
        if state != "none":
            return DONE, "The English picture plan exists."
        return (RUNNING, "The English film job is searching and planning pictures and videos.") if self._english_film_active() else (PENDING, "Starts with the English film job.")

    def _picture_review(self) -> tuple[str, str | None]:
        state = VG.status(self.db, self.case.id)["state"]
        if state == "approved":
            return DONE, "You approved the pictures and videos."
        if state == "awaiting_owner":
            return WAITING, "Needs you: review the pictures and videos. No film is directed or rendered before."
        return PENDING, "Opens when the picture plan exists."

    def _spoken_text(self) -> tuple[str, str | None]:
        if source_spoken_ready(self.db, self.case.id) is not None:
            return DONE, "The English spoken text with first-person turns exists."
        return (RUNNING, "The English film job writes it from your story.") if self._english_film_active() else (PENDING, "Written by the English film job from your story.")

    def report(self) -> list[dict]:
        steps = {"story": self._story, "sources": self._sources, "visual_research": self._visual_research, "picture_review": self._picture_review,
                 "spoken_text": self._spoken_text, **{name: (lambda n=name: self._run_step(n)) for name in ("films", "titles", "shorts", "publish")}}
        out = []
        for phase in ai_config.autopilot2.phases:
            status, detail = steps[phase["key"]]()
            out.append({"key": phase["key"], "label": phase["label"], "status": status, "detail": detail})
        return out
