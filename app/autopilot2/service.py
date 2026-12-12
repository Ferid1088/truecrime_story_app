"""Autopilot2: the owner gives the English final story (and links for pictures, videos and audio); the app trusts the story, saves it as the case's approved final (`app/services/owner_story.py`: no research, story writing or
fact verification), searches pictures and videos in his links and on its own, and then drives the same autopilot run as the main Autopilot (`app/autopilot/runner.py`): English film job (spoken text, the owner's picture review), the
adapted languages, titles (English first, his review), Shorts, publishing plan. Autopilot2 only touches cases it created (`Case.origin`)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.api.deps import duplicate_or_409, unique_slug
from app.autopilot import production as PR
from app.autopilot import service as SV
from app.autopilot2 import sources as SRC
from app.autopilot2.phases import CasePhases
from app.core.ai_config import ai_config
from app.db.models import AutopilotRun, Case
from app.lifecycle import case_archive
from app.lifecycle.identity import Identity
from app.lifecycle.status import set_resolution
from app.services.owner_story import OwnerStory, OwnerStoryError, owner_story_of


class Autopilot2Error(ValueError):
    """The submission is refused; the message is for the owner."""


@dataclass
class Submission:
    title: str
    resolution_status: str
    story: str
    sources: str = ""
    location: str | None = None
    incident_date: str | None = None
    people: list[str] = field(default_factory=list)
    film_max_minutes: float | None = None
    film_variant: str | None = None            # None takes `autopilot2.default_film_variant`
    start: bool = True
    force: bool = False


class Autopilot2:
    def __init__(self, db: Session, gen=None, video_reader=None):
        self.db, self.gen = db, gen
        self.video_reader = video_reader
        self.cfg = ai_config.autopilot2

    # -- what the owner typed, checked without saving anything ---------------------------------------------------------------
    def check(self, sub: Submission) -> dict:
        title = " ".join(sub.title.split())
        if not title:
            raise Autopilot2Error("The case needs a title (for example 'Murder of Jane Doe').")
        if sub.resolution_status not in self.cfg.resolution_statuses:
            raise Autopilot2Error(f"The case must be {' or '.join(self.cfg.resolution_statuses)}; got {sub.resolution_status!r}.")
        if not sub.story.strip():
            raise Autopilot2Error("The English story is empty: paste your story.")
        if sub.film_variant is not None and sub.film_variant not in {v["key"] for v in self.cfg.film_variants}:
            raise Autopilot2Error(f"The film variant must be one of {', '.join(v['key'] for v in self.cfg.film_variants)}; got {sub.film_variant!r}.")
        try:
            lines = SRC.parse(sub.sources)
            report = OwnerStory(self.db, self.gen).check(Case(language=ai_config.language_pipeline.draft_language), sub.story.replace("\r\n", "\n").strip())
        except (SRC.SourceError, OwnerStoryError) as exc:
            raise Autopilot2Error(str(exc)) from exc
        return {"title": title, "story": report, "sources": [{"url": x.url, "category": x.category} for x in lines], "lines": lines}

    # -- the case --------------------------------------------------------------------------------------------------------------
    def _create_case(self, sub: Submission, title: str) -> Case:
        identity = Identity.build("new", None, title, aliases=[], people=sub.people, location=sub.location, dates=[sub.incident_date])
        duplicate_or_409(self.db, identity, sub.force)
        case = Case(canonical_title=title, slug=unique_slug(self.db, title), language=ai_config.language_pipeline.draft_language, aliases_json="[]",
                    people_json=json.dumps(sub.people, ensure_ascii=False), location=sub.location, incident_date=sub.incident_date, origin=self.cfg.origin,
                    film_variant=sub.film_variant or self.cfg.default_film_variant)
        self.db.add(case)
        self.db.flush()
        set_resolution(self.db, case, sub.resolution_status, changed_by="user", reason="set by the owner in Autopilot2", commit=False)
        self.db.commit()
        self.db.refresh(case)
        return case

    async def submit(self, sub: Submission) -> dict:
        checked = self.check(sub)
        case = self._create_case(sub, checked["title"])
        saved = await SRC.OwnerSources(self.db, case, *([self.video_reader] if self.video_reader else [])).save(checked["lines"])
        try:
            await OwnerStory(self.db, self.gen).submit(case, checked["title"], sub.story, sub.film_max_minutes)
        except Exception:
            case_archive.archive(self.db, case)           # a case without its story is not worked on; the owner submits again (with force) after the cause is gone
            raise
        run = self.start(case) if sub.start else None
        return {"case_id": case.id, "run_id": run.id if run else None, "story_checks": checked["story"], "sources": saved, **self.view(case)}

    # -- the run -----------------------------------------------------------------------------------------------------------------
    def owns(self, case: Case) -> bool:
        return case.origin == self.cfg.origin

    def blockers(self, case: Case) -> list[str]:
        out = []
        if not self.owns(case):
            out.append("This case was not made in Autopilot2.")
        if case.resolution_status not in self.cfg.resolution_statuses:
            out.append(f"This case is {case.resolution_status}; Autopilot2 produces {' / '.join(self.cfg.resolution_statuses)} cases.")
        if owner_story_of(self.db, case.id) is None:
            out.append("The case has no saved English story.")
        run = PR.latest_run(self.db, case)
        if run is not None and run.status in SV.ACTIVE_RUN:
            out.append("A run for this case is already going.")
        return out

    @staticmethod
    def languages() -> list[str]:
        """The languages of a run made here: the main Autopilot's, then the extra ones (`autopilot2.extra_languages`, Swedish), each a language the pipeline can produce."""
        extra = [lang for lang in ai_config.autopilot2.extra_languages if lang in ai_config.multilingual.producible_languages]
        return [*SV.default_languages(), *[lang for lang in extra if lang not in SV.default_languages()]]

    def start(self, case: Case) -> AutopilotRun:
        """The same run as the main Autopilot's: research and story phases are already done (the owner's story and its facts exist), so it goes straight to the English film job and the owner's picture review."""
        reasons = self.blockers(case)
        if reasons:
            raise Autopilot2Error(" ".join(reasons))
        languages = self.languages()
        PR.save_languages(self.db, case, languages)
        return PR.open_run(self.db, case, languages)

    # -- the views ---------------------------------------------------------------------------------------------------------------
    def view(self, case: Case) -> dict:
        run = PR.latest_run(self.db, case)
        return {"case": {"id": case.id, "title": case.canonical_title, "resolution_status": case.resolution_status, "film_max_minutes": case.film_max_minutes, "film_variant": case.film_variant,
                         "created_at": case.created_at, "archived": case.archived_at is not None},
                "run": {"id": run.id, "status": run.status, "needs_you": json.loads(run.needs_you_json or "[]")} if run else None,
                "phases": CasePhases(self.db, case).report(),
                "links": {"pictures_review": f"/documentary/{case.id}/review", "title_review": "/title-review", "case": f"/cases/{case.id}"}}

    def cases(self) -> list[dict]:
        rows = self.db.query(Case).filter(Case.origin == self.cfg.origin).order_by(Case.id.desc()).all()
        return [self.view(case) for case in rows]

    # -- a case that already has the owner's story ---------------------------------------------------------------------------------
    def adopt(self, case: Case) -> dict:
        """Takes an existing case whose approved English final is the owner's own story under Autopilot2: only its origin changes (nothing is recreated, re-imported or started; its sources, pictures and texts stay).
        Its phases are read from the database like any other Autopilot2 case; `start` opens the run when the owner wants it."""
        if owner_story_of(self.db, case.id) is None:
            raise Autopilot2Error("The case has no owner-written English story; only such a case can be adopted.")
        case.origin = self.cfg.origin
        self.db.commit()
        return self.view(case)
