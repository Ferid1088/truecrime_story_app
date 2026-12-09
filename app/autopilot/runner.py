"""The autopilot's orchestrator. One run walks the existing stages in order: research, the texts of
every language, one film job per language, the title suggestions, the Shorts, and the dry-run
publish queue. It adds no new way of producing anything and bypasses no gate: whatever only the
owner may decide, or whatever stopped, goes on the run's "needs you" list with a plain reason.

Every phase looks at what exists in the database and does only what is missing, so a restart of
the worker (or a retry of a film job through the app) simply carries on."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.autopilot import publish as P
from app.autopilot import state as S
from app.core.ai_config import ai_config
from app.db.base import SessionLocal
from app.db.models import (
    AutopilotRun,
    Case,
    CaseTitleCandidate,
    ChannelSetting,
    DocumentaryJob,
    Fact,
    RenderedShort,
    ShortProductionJob,
    StoryVersion,
    Video,
)
from app.documentary.mvp import visual_gate as VG
from app.documentary.pipeline.errors import JobPaused
from app.identity.titles import approved_title
from app.services.budget import BudgetService, BudgetStopped
from app.utils import utc_now

log = logging.getLogger("truecrime.autopilot")

FILM_DONE = ("completed", "completed_warnings")
FILM_ACTIVE = ("queued", "running", "cancelling")
SHORT_ACTIVE = ("queued", "running", "awaiting_voice")
TERMINAL = ("completed", "cancelled")


class Blocked(Exception):
    """A phase cannot go on without the owner (or a fix): the reason is shown on the run page."""

    def __init__(self, kind: str, message: str, language: str | None = None):
        super().__init__(message)
        self.kind, self.language = kind, language


class Paused(Exception):
    """The run's case was paused (or the global stop is on): the run waits in
    "paused" until the case control resumes it."""


class Cancelled(Exception):
    pass


class Ports:
    """The calls that reach providers. The runner never names a model; tests replace this class."""

    async def authorize(self) -> None:
        from app.api import deps

        try:
            await deps.require_generation_authorized()
            await deps.require_search_available()
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
            raise Blocked("provider", str(detail.get("message") or detail)) from exc

    async def research(self, db: Session, case: Case, check_cancel: Callable[[], None]) -> None:
        from app.documentary.jobs import research_case

        await research_case(db, case, check_cancel)

    async def write_texts(self, db: Session, case: Case, languages: list[str]) -> dict:
        from app.language_pipeline.orchestrator import LanguagePipeline
        from app.naming.agent import default_embedder
        from app.services.readiness import build_readiness

        minutes = float(ai_config.language_pipeline.requested_minutes_default)
        report = build_readiness(db, case.id, minutes)
        status = report["master_readiness"]["status"]
        if status in ("incomplete_evidence", "failed", "insufficient_research"):
            raise Blocked("evidence", f"The evidence is not enough to write the film "
                                      f"({report['master_readiness']['reason']}).")
        return await LanguagePipeline(embedder=default_embedder()).run_case(
            case.id, story_languages(languages), minutes, parallel_languages=True)

    async def write_titles(self, db: Session, case: Case, languages: list[str], selected: list[str]) -> None:
        from app.covers import photo_gate as photos
        from app.covers import text_gate as texts
        from app.naming import agent as naming_agent
        from app.naming import api as naming_api
        from app.shortform import pack as creative_pack

        await creative_pack.ensure(db, case, naming_api._gen(), selected)         # every title, cover text and Short of the case's selected languages, once per case: two creative requests
        await naming_agent.generate_case_titles(
            db, case, naming_api._gen(), naming_api._embedder(), languages)
        await photos.choose_automatically(db, case)          # the owner's rule: covers show photographs with a woman on them, chosen by the app unless he chose himself
        for lang in languages:          # the owner's rule: no title or cover text of any language stands unless it is about the erotic, sexual or betrayal side of the case
            outcome = await texts.enforce(db, case, lang, naming_api._gen())
            if outcome["failed"]:
                raise RuntimeError(f"The {lang} texts that still fail the owner's theme rule after every rewrite: {', '.join(outcome['failed'])}")
            photos.make_for_language(db, case, lang)          # this language's covers are made with the chosen photographs (the owner's choice, else the app's)


def story_languages(selected: list[str]) -> list[str]:
    """The languages that write a story of their own once the English final is approved. An adapted language (config audiodrama.film_adaptation) writes none: its spoken text is adapted from the
    English spoken text inside its film job. The others (all of them when `film_adaptation.enabled` is false, the explicit switch back) are written in parallel; which films are made stays the owner's saved choice."""
    from app.autopilot import service as SV

    return [lang for lang in dict.fromkeys([*selected, *SV.default_languages()]) if not is_adapted(lang)]


def approved_final(db: Session, case_id: int, language: str) -> StoryVersion | None:
    return (db.query(StoryVersion)
            .filter(StoryVersion.case_id == case_id, StoryVersion.kind == "final",
                    StoryVersion.language == language, StoryVersion.approved_at.isnot(None),
                    StoryVersion.status != "retired")
            .order_by(StoryVersion.id.desc()).first())


def is_adapted(language: str) -> bool:
    """A language whose spoken text is adapted from the source language's spoken text (config audiodrama.film_adaptation): it writes no story of its own."""
    from app.audiodrama.film_adapt import uses_adaptation

    return uses_adaptation(language)


def adaptation_source_language() -> str:
    return ai_config.audiodrama_settings().film_adaptation.source_language


def source_spoken_ready(db: Session, case_id: int) -> StoryVersion | None:
    """The source language's (English) spoken version of the film with its first-person turns, made from its approved final: what every adapted language waits for. None while it does not exist."""
    from app.documentary.blueprint import latest_blueprint
    from app.documentary.jobs import latest_spoken

    final = approved_final(db, case_id, adaptation_source_language())
    blueprint = latest_blueprint(db, final.id) if final is not None else None
    if blueprint is None:
        return None
    spoken = latest_spoken(db, final, adaptation_source_language(), blueprint.id, whole_film=True)
    if spoken is None or not (json.loads(spoken.narrative_structure or "{}").get("perspective")):
        return None
    return spoken


def own_text_ready(db: Session, case_id: int, language: str) -> bool:
    """A language's own text is there: its approved final story, or for an adapted language its adapted spoken version of the source language's final (written by its film job)."""
    if not is_adapted(language):
        return approved_final(db, case_id, language) is not None
    final = approved_final(db, case_id, adaptation_source_language())
    if final is None:
        return False
    row = (db.query(StoryVersion)
           .filter(StoryVersion.case_id == case_id, StoryVersion.kind == "spoken", StoryVersion.language == language,
                   StoryVersion.master_version_id == final.id, StoryVersion.status != "archived")
           .order_by(StoryVersion.id.desc()).first())
    return row is not None and bool(json.loads(row.narrative_structure or "{}").get("perspective"))


def live_titles(db: Session, case_id: int, language: str) -> list[CaseTitleCandidate]:
    return (db.query(CaseTitleCandidate)
            .filter(CaseTitleCandidate.case_id == case_id, CaseTitleCandidate.language == language,
                    CaseTitleCandidate.status != "rejected")
            .order_by(CaseTitleCandidate.id).all())


PHASE_LABEL = {"research": "Research", "texts": "Writing the texts", "titles": "Title suggestions"}


def explain_unapproved(db: Session, case_id: int, language: str) -> str | None:
    """Why the newest final text of a language is not approved, in the words of its own checks."""
    final = (db.query(StoryVersion)
             .filter(StoryVersion.case_id == case_id, StoryVersion.kind == "final",
                     StoryVersion.language == language, StoryVersion.status != "retired")
             .order_by(StoryVersion.id.desc()).first())
    if final is None:
        return None
    notes = json.loads(final.critic_notes or "{}")
    issues = (notes.get("checks") or {}).get("open_issues") or []
    if issues:
        return "; ".join(f"{i.get('severity')} {i.get('kind')}: {i.get('problem')}" for i in issues)
    failures = (notes.get("quality_gates") or {}).get("failures") or []
    return "; ".join(map(str, failures)) or None


class AutopilotRunner:
    def __init__(self, session_factory=SessionLocal, ports: Ports | None = None,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep):
        self.session_factory = session_factory
        self.ports = ports or Ports()
        self.sleep = sleep
        self.cfg = ai_config.autopilot_settings()
        # the texts of all languages are written off the pass path: one task per run, so a
        # language's film starts as soon as its own final is approved instead of waiting for
        # every language's text
        self._texts_tasks: dict[int, asyncio.Task] = {}

    # -- the loop --------------------------------------------------------------------------
    async def run(self, run_id: int) -> None:
        while True:
            db = self.session_factory()
            try:
                run = db.get(AutopilotRun, run_id)
                if run is None or run.status in TERMINAL:
                    self._texts_tasks.pop(run_id, None)
                    return
                try:
                    finished = await self.advance(db, run)
                except Cancelled:
                    return
                except (Paused, JobPaused):
                    run = db.get(AutopilotRun, run_id)
                    if run is not None:
                        run.status = "paused"
                        run.updated_at = utc_now()
                        db.commit()
                    return
                except Exception as exc:  # noqa: BLE001 - one bad pass must not end the run
                    log.exception("autopilot run %s: pass failed", run_id)
                    db.rollback()
                    self._record_crash(db, run_id, exc)
                    finished = False
                if finished:
                    return
            finally:
                db.close()
            await self.sleep(self.cfg.tick_seconds)

    def _record_crash(self, db: Session, run_id: int, exc: Exception) -> None:
        run = db.get(AutopilotRun, run_id)
        assert run is not None
        S.add_need(run, "run:all:autopilot_error", "autopilot_error",
                   f"The autopilot hit an unexpected error and will try again: "
                   f"{type(exc).__name__}: {exc}"[:400])
        run.status, run.error = "waiting_owner", str(exc)[:1000]
        db.commit()

    async def advance(self, db: Session, run: AutopilotRun) -> bool:
        """One pass over the phases. True when the run is complete."""
        from app.services import english_hold

        if english_hold.holding(db):
            return False                       # the owner's one-time hold after the English film: no new phase, no new job, until he releases it
        case = db.get(Case, run.case_id)
        assert case is not None
        planned = self._still_selectable(json.loads(run.languages_json))
        languages = self._wave(db, run, case, planned)
        self._open_wave(run, languages)
        S.drop_blocking_needs(run)
        run.status, run.error, run.updated_at = "running", None, utc_now()
        db.commit()
        if S.step_status(run, "texts") == "done":
            await self._other_stories(db, run, case, languages)           # a run whose texts were finished before the other languages joined still gets their stories
        for phase in S.PHASES:
            if S.step_status(run, phase) == "done":
                continue
            self._check_cancel(db, run)
            S.set_step(run, phase, "running")
            try:
                done = await getattr(self, f"_{phase}")(db, run, case, languages)
            except Blocked as b:
                S.add_need(run, f"{phase}:{b.language or 'all'}:{b.kind}", b.kind, str(b),
                           language=b.language)
                done = False
            except BudgetStopped as stop:
                S.add_need(run, f"{phase}:all:budget", "budget", stop.reason)
                done = False
            waiting = any(n["blocking"] and n["key"].startswith(f"{phase}:") for n in S.needs(run))
            S.set_step(run, phase, "done" if done else ("waiting" if waiting else "running"),
                       S.step_detail(run, phase))
            db.commit()
            # Research must finish before writing can start.  Film jobs are allowed to start for languages whose text is already approved while the remaining
            # language texts are being written, and titles, Shorts and the dry-run publish queue work on every language that is ready for them,
            # without waiting for the films of the other languages.
            if phase == "films" and languages != planned:
                # the legacy English-first rule (English alone is being made): nothing after the films, and no other language, starts until it is approved
                for later in ("titles", "shorts", "publish"):
                    if S.step_status(run, later) != "done":
                        S.set_step(run, later, "pending")
                db.commit()
                break
            if phase == "research" and not done:
                break
        all_done = all(S.step_status(run, p) == "done" for p in S.PHASES)
        blocking = any(n["blocking"] for n in S.needs(run))
        run.status = "completed" if all_done else ("waiting_owner" if blocking else "running")
        run.stage = next((p for p in S.PHASES if S.step_status(run, p) != "done"), None)
        run.updated_at = utc_now()
        if all_done:
            run.completed_at = utc_now()
        db.commit()
        return all_done

    def _still_selectable(self, planned: list[str]) -> list[str]:
        """The languages of a run that the autopilot still produces: a run started before a language was taken out of config autopilot.languages (Persian, 2026-12-08) goes on without it. Its saved data stays."""
        gone = [lang for lang in planned if lang not in self.cfg.languages]
        if gone:
            log.info("the run leaves out %s: no longer an autopilot language", ", ".join(gone))
        return [lang for lang in planned if lang in self.cfg.languages]

    def _wave(self, db: Session, run: AutopilotRun, case: Case, planned: list[str]) -> list[str]:
        """The languages this pass works on: with config mvp.review.require_english_first, English alone until its film is
        finished and approved, then all that were chosen (they start together; a language the owner skipped is not in
        `planned`); without it, every chosen language from the start."""
        english = ai_config.language_pipeline.draft_language
        if (not ai_config.mvp().review.require_english_first or english not in planned or len(planned) == 1
                or S.recall(run, "films", "all_languages_open", False)):
            return planned
        job_id = S.film_job_ids(run).get(english)
        film = db.get(DocumentaryJob, job_id) if job_id else None
        from app.documentary.mvp import review as RV

        if film is not None and film.status in FILM_DONE and RV.english_approved(db, case.id):
            S.remember(run, "films", "all_languages_open", True)
            return planned
        return [english]

    @staticmethod
    def _open_wave(run: AutopilotRun, languages: list[str]) -> None:
        """When more languages join (English was approved), the phases that were finished for the smaller set are
        open again for the larger one."""
        before = S.recall(run, "films", "wave_size", None)
        if before is not None and len(languages) > before:
            for phase in ("texts", "films", "titles", "shorts", "publish"):
                S.set_step(run, phase, "pending")
            S.set_attempts(run, "texts", 0)
        S.remember(run, "films", "wave_size", len(languages))

    def _check_cancel(self, db: Session, run: AutopilotRun) -> None:
        db.refresh(run)
        if run.status == "cancelled":
            raise Cancelled()
        from app.services import case_control
        if (case_control.global_stop_active(db)
                or case_control.case_held(db, run.case_id)):
            raise Paused()

    def _budget(self, db: Session, case: Case) -> None:
        BudgetService(db).check(case.id, "autopilot")

    # -- phases ------------------------------------------------------------------------------
    async def _try(self, db: Session, run: AutopilotRun, phase: str, call, *,
                   settled_on_return: bool) -> None:
        """One paid call of a phase, at most `max_attempts_per_phase` times per run: after that the
        autopilot only reports why it stopped. A call that returns is settled when its outcome is
        deterministic (the same inputs would give the same unapproved text)."""
        limit = self.cfg.max_attempts_per_phase
        if S.attempts(run, phase) >= limit:
            failure = S.recall(run, phase, "failure")
            if failure:
                raise Blocked(failure["kind"], failure["message"])
            return
        await self.ports.authorize()
        S.set_attempts(run, phase, S.attempts(run, phase) + 1)
        db.commit()
        try:
            await call()
        except (Cancelled, Paused, JobPaused, BudgetStopped):
            raise
        except Blocked as b:
            S.remember(run, phase, "failure", {"kind": b.kind, "message": str(b)})
            S.set_attempts(run, phase, limit)
            db.commit()
            raise
        except Exception as exc:  # noqa: BLE001 - shown to the owner
            message = f"{PHASE_LABEL[phase]} stopped: {exc}"
            S.remember(run, phase, "failure", {"kind": f"{phase}_failed", "message": message})
            db.commit()
            raise Blocked(f"{phase}_failed", message) from exc
        S.remember(run, phase, "failure", None)
        if settled_on_return:
            S.set_attempts(run, phase, limit)
        db.commit()

    async def _research(self, db: Session, run: AutopilotRun, case: Case, languages) -> bool:
        if db.query(Fact).filter(Fact.case_id == case.id).count():
            return True
        self._budget(db, case)
        await self._try(db, run, "research",
                        lambda: self.ports.research(db, case, lambda: self._check_cancel(db, run)),
                        settled_on_return=False)
        return bool(db.query(Fact).filter(Fact.case_id == case.id).count())

    async def _write_texts(self, case_id: int, languages: list[str]) -> dict:
        """One pass's background work: the shared draft, the English final, then the other
        languages in parallel. Runs on its own session, off the pass path — the run keeps
        advancing so a finished language's film starts while the rest are still written."""
        db = self.session_factory()
        try:
            case = db.get(Case, case_id)
            assert case is not None
            return await self.ports.write_texts(db, case, languages)
        finally:
            db.rollback()  # release the connection; close() would detach shared fixtures

    async def _other_stories(self, db: Session, run: AutopilotRun, case: Case, languages) -> None:
        """The selected languages' stories are approved: the stories of every other autopilot language are written now, once per run, in parallel from the approved English final, off the pass
        path (their films are not made unless the owner saved them)."""
        others = [lang for lang in story_languages(list(languages)) if lang not in languages and approved_final(db, case.id, lang) is None]
        if approved_final(db, case.id, ai_config.language_pipeline.draft_language) is None:
            return
        if not others or S.recall(run, "texts", "other_stories_started", False) or self._texts_tasks.get(run.id) is not None:
            return
        self._budget(db, case)
        S.remember(run, "texts", "other_stories_started", True)
        db.commit()
        self._texts_tasks[run.id] = asyncio.create_task(self._write_texts(case.id, list(languages)))

    async def _texts(self, db: Session, run: AutopilotRun, case: Case, languages) -> bool:
        languages = [lang for lang in languages if not is_adapted(lang)]          # an adapted language writes no story: its spoken text comes after the English spoken text, inside its film job
        if all(approved_final(db, case.id, lang) is not None for lang in languages):
            await self._other_stories(db, run, case, languages)
            return True
        self._budget(db, case)
        approved = sum(approved_final(db, case.id, lang) is not None for lang in languages)
        outcomes = S.recall(run, "texts", "outcomes", {})
        # A previous pass may have reached the attempt limit because English was still open.
        # English can become approved later (for example when its documentary job finishes),
        # so that old base-block is recoverable automatically.  Treat it as a new text fan-out,
        # without asking the owner to click anything and without retrying already approved text.
        english = ai_config.language_pipeline.draft_language
        base_recovered = (
            approved < len(languages)
            and approved_final(db, case.id, english) is not None
            and any("no approved" in str(outcomes.get(lang) or "").lower()
                    for lang in languages if lang != english)
        )
        provider_review_recovered = (
            approved < len(languages)
            and not S.recall(run, "texts", "provider_fallback_retry_used", False)
            and any(
                any(marker in str(outcomes.get(lang) or "").lower()
                    for marker in ("permission/quota", "content-risk", "risk rule"))
                for lang in languages if lang != english
            )
        )
        if base_recovered or provider_review_recovered:
            S.set_attempts(run, "texts", 0)
            S.remember(run, "texts", "failure", None)
            S.remember(run, "texts", "outcomes", {})
            if provider_review_recovered:
                S.remember(run, "texts", "provider_fallback_retry_used", True)
            outcomes = {}
        if approved > S.recall(run, "texts", "approved", 0):
            # more texts are approved than at the last attempt (the owner got one through):
            # the languages that wait on it may be tried again
            S.set_attempts(run, "texts", 0)
        limit = self.cfg.max_attempts_per_phase
        task = self._texts_tasks.get(run.id)
        if task is None and S.attempts(run, "texts") < limit:
            try:
                await self.ports.authorize()
            except HTTPException as exc:
                detail = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
                raise Blocked("provider", str(detail.get("message") or detail)) from exc
            S.set_attempts(run, "texts", S.attempts(run, "texts") + 1)
            db.commit()
            task = asyncio.create_task(self._write_texts(case.id, languages))
            self._texts_tasks[run.id] = task
            await asyncio.sleep(0)  # one slice: a cheap fake or a cached draft settles inline
        if task is not None:
            if not task.done():
                return False
            self._texts_tasks.pop(run.id, None)
            if task.cancelled():
                return False
            err = task.exception()
            if err is not None:
                if isinstance(err, (Cancelled, Paused, JobPaused, BudgetStopped)):
                    raise err
                if isinstance(err, Blocked):
                    S.remember(run, "texts", "failure",
                               {"kind": err.kind, "message": str(err)})
                    S.set_attempts(run, "texts", limit)
                    db.commit()
                    raise err
                message = f"{PHASE_LABEL['texts']} stopped: {err}"
                S.remember(run, "texts", "failure",
                           {"kind": "texts_failed", "message": message})
                db.commit()
                raise Blocked("texts_failed", message) from err
            result = task.result() or {}
            S.remember(run, "texts", "outcomes", {
                o["language"]: o.get("error") or o.get("status")
                for o in result.get("languages", [])})
            S.remember(run, "texts", "failure", None)
            # a finished write is settled: a text that stayed unapproved is not paid for again
            S.set_attempts(run, "texts", limit)
            db.commit()
        else:
            failure = S.recall(run, "texts", "failure")
            if failure:
                raise Blocked(failure["kind"], failure["message"])
        db.expire_all()
        S.remember(run, "texts", "approved",
                   sum(approved_final(db, case.id, lang) is not None for lang in languages))
        outcomes = S.recall(run, "texts", "outcomes", {})
        still = [lang for lang in languages if approved_final(db, case.id, lang) is None]
        for lang in still:
            why = explain_unapproved(db, case.id, lang) or outcomes.get(lang) or "its gates are open"
            S.add_need(run, f"texts:{lang}:not_approved", "text_not_approved",
                       f"The {lang} final text is not approved: {why}.", language=lang)
        return not still

    async def _films(self, db: Session, run: AutopilotRun, case: Case, languages) -> bool:
        ids = S.film_job_ids(run)
        from app.documentary import jobs as J

        english = ai_config.language_pipeline.draft_language
        for lang in sorted(languages, key=lambda lg: lg != english):
            if lang in ids:
                continue
            if is_adapted(lang):
                # the English final is the master of an adapted language's film; its job begins with the adaptation, which needs the English spoken text (the job refuses to start without it)
                final = approved_final(db, case.id, adaptation_source_language()) if source_spoken_ready(db, case.id) is not None else None
            else:
                final = approved_final(db, case.id, lang)
            if final is None:
                continue          # a language's film starts the moment its own text is there: its final story, or for an adapted language the English spoken text it is adapted from
            self._budget(db, case)
            await self.ports.authorize()
            job = J.create_job(db, case, final, [lang], "full", None, self.cfg.render_profile)
            ids[lang] = job.id
            run.film_job_ids_json = json.dumps(ids)
            db.commit()
            J.launch(job.id)
        finished = 0
        for lang, job_id in ids.items():
            film = db.get(DocumentaryJob, job_id)
            if film is None:
                continue
            db.refresh(film)
            if film.status in FILM_DONE:
                if lang in self.cfg.owner_approval_languages and not self._film_approved(db, case.id, lang):
                    S.add_need(run, f"films:{lang}:film_review", "film_review",
                               f"Review and approve the {lang} film (its pictures and its render): "
                               + ("the other languages start after this." if lang == english
                                  else "the other languages go on without waiting for it."), language=lang)
                    continue
                finished += 1
            elif film.status not in FILM_ACTIVE:
                if self._auto_resume_transient_film(db, film, J) or self._resume_after_visual_approval(db, case.id, film, J):
                    continue
                if VG.WAITING_MARK in (film.error or "") or "waits for your decision" in (film.error or ""):
                    S.add_need(run, "films:all:visual_approval", "visual_approval",
                               "Review and approve the case's pictures and videos (Review pictures). No film is directed or rendered before; every language goes on by itself afterwards.")
                    continue
                S.add_need(run, f"films:{lang}:film_stopped", "film_stopped",
                           f"The {lang} film (job {film.id}) is {film.status}: "
                           f"{film.error or 'no reason recorded'}", language=lang)
        detail = f"{finished} of {len(languages)} films finished"
        waiting = [lang for lang in languages if lang not in ids and is_adapted(lang)]
        if waiting:
            detail += f"; {', '.join(waiting)} wait for the {adaptation_source_language()} spoken text they are adapted from"
        if not VG.status(db, case.id)["open"]:
            detail += "; no film is directed or rendered before you approve the case's pictures and videos"
        S.set_step(run, "films", "running", detail)
        return finished == len(languages)

    @staticmethod
    def _film_approved(db: Session, case_id: int, language: str) -> bool:
        from app.documentary.mvp import review as RV

        row = RV.current(db, case_id, language)
        return row is not None and row.state == "APPROVED"

    @staticmethod
    def _resume_after_visual_approval(db: Session, case_id: int, film: DocumentaryJob, jobs_module) -> bool:
        """A film that stopped to wait for the owner's approval of the case's pictures goes on by itself once the approval is given (no click on every language)."""
        message = film.error or ""
        waiting = VG.WAITING_MARK in message or "waits for your decision" in message         # the gate itself, and the English film's first stop for the owner's review
        if film.status != "failed" or not waiting or not VG.status(db, case_id)["open"]:
            return False
        jobs_module.prepare_resume(film)
        db.commit()
        jobs_module.launch(film.id)
        return True

    @staticmethod
    def _auto_resume_transient_film(db: Session, film: DocumentaryJob, jobs_module) -> bool:
        """Retry bounded provider overloads without turning them into owner blockers."""
        if film.status != "failed":
            return False
        error = (film.error or "").lower()
        transient_markers = (
            "http 503", "http 429", "cpu overloaded", "temporarily unavailable",
            "timed out", "timeout", "connection reset", "connection refused",
            "completion truncated at max_tokens", "non-json output",
            "http 500", "http 502", "empty response", "model unavailable",
        )
        if not any(marker in error for marker in transient_markers):
            return False
        from app.core.config import settings

        # ``auto_resumes`` predates provider retry handling and is also used by
        # worker-crash recovery.  Use the dedicated provider budget here so a
        # couple of crash recoveries do not consume the film's transient retry
        # allowance.
        limit = max(1, settings.job_max_provider_retries)
        if (film.auto_resumes or 0) >= limit:
            return False
        jobs_module.prepare_resume(film, count_auto_resume=True)
        db.commit()
        jobs_module.launch(film.id)
        return True

    def _ready_jobs(self, db: Session, run: AutopilotRun) -> dict[str, DocumentaryJob]:
        out = {}
        for lang, job_id in S.film_job_ids(run).items():
            job = db.get(DocumentaryJob, job_id)
            if job is not None and job.status in FILM_DONE:
                out[lang] = job
        return out

    @staticmethod
    def _source_texts_settled(db: Session, case: Case) -> bool:
        from app.shortform import pack as creative_pack

        return creative_pack.settled_source(db, case) is not None

    async def _titles(self, db: Session, run: AutopilotRun, case: Case, languages) -> bool:
        from app.shortform import pack as creative_pack

        target = ai_config.case_naming.candidates_per_language
        ready = [lang for lang in languages if own_text_ready(db, case.id, lang)]      # a title needs the case and the language's own text (its final story, or its adapted spoken text), not its film
        tried = S.recall(run, "titles", "tried", [])
        source = ai_config.creative_pack.source_language
        source_settled = source not in languages or self._source_texts_settled(db, case)

        def lacks(lang: str) -> bool:
            """Titles are not enough: the language also needs its creative pack (Short titles, cover texts), made once."""
            return len(live_titles(db, case.id, lang)) < target or not creative_pack.has_pack(db, case.id, lang)

        short = [lang for lang in ready
                 if lacks(lang) and lang not in tried
                 and (lang == source or source_settled)]          # the source language (English) first: the other languages' titles and cover texts are made from its texts, after the owner's review
        if short:
            self._budget(db, case)
            await self._try(db, run, "titles", lambda: self.ports.write_titles(db, case, short, languages),
                            settled_on_return=False)
            S.remember(run, "titles", "tried", sorted({*tried, *short}))
            S.set_attempts(run, "titles", 0)           # each batch of newly ready languages is its own call: the limit counts failures in a row
            db.commit()
            db.expire_all()
            tried = S.recall(run, "titles", "tried", [])
        for lang in ready:
            have = len(live_titles(db, case.id, lang))
            if have < target and (lang == source or source_settled):
                S.add_need(run, f"titles:{lang}:titles_short", "titles_short",
                           f"Only {have} of {target} title suggestions exist for {lang}.",
                           language=lang)
            if lang in tried and not creative_pack.has_pack(db, case.id, lang):
                S.add_need(run, f"titles:{lang}:pack_missing", "pack_missing",
                           f"The Short titles and cover texts of {lang} could not be made (the creative pack failed); see the log, then run the titles again.",
                           language=lang, blocking=False)
        return len(ready) == len(languages) and source_settled and all(
            len(live_titles(db, case.id, lang)) >= target and (lang in tried or not lacks(lang)) for lang in ready)

    async def _shorts(self, db: Session, run: AutopilotRun, case: Case, languages) -> bool:
        from app.shortform.pipeline import enqueue_for_finished_job

        jobs = self._ready_jobs(db, run)
        for job in jobs.values():
            if not db.query(ShortProductionJob).filter(
                    ShortProductionJob.film_job_id == job.id).count():
                enqueue_for_finished_job(db, job.id)
        rows = (db.query(ShortProductionJob)
                .filter(ShortProductionJob.film_job_id.in_([j.id for j in jobs.values()]))
                .all()) if jobs else []
        for row in rows:
            if row.status == "failed":
                S.add_need(run, f"shorts:{row.id}:short_failed", "short_failed",
                           f"A {row.language or ''} Shorts item failed: {row.error}",
                           language=row.language)
            elif row.status == "awaiting_voice" and row.language:
                waiting = sum(r.status == "awaiting_voice" and r.language == row.language for r in rows)
                S.add_need(run, f"shorts:{row.language}:approve_short_voices", "approve_short_voices",
                           f"The voices of {waiting} {row.language} Shorts wait for your approval before the Shorts are filmed.", language=row.language)
            elif row.status == "skipped":
                S.add_need(run, f"shorts:{row.id}:short_skipped", "short_skipped",
                           f"A {row.language or ''} short was skipped by its gate: {row.error}",
                           language=row.language, blocking=False)
        S.set_step(run, "shorts", "running",
                   f"{sum(r.status == 'done' for r in rows)} of {len(rows)} Shorts items done")
        return (len(jobs) == len(languages) and bool(rows)
                and not any(r.status in SHORT_ACTIVE or r.status == "failed" for r in rows))

    def _plan_ready(self, db: Session, run: AutopilotRun, case: Case, languages) -> list[str]:
        """The languages whose part of the dry-run publish queue can be planned: their film is finished, their titles exist and their Shorts are settled (done, skipped or
        queued by nobody). A language never waits for another language's film."""
        target = ai_config.case_naming.candidates_per_language
        ready = []
        for lang, job in self._ready_jobs(db, run).items():
            if lang not in languages or len(live_titles(db, case.id, lang)) < target:
                continue
            rendered = db.query(Video).filter(Video.job_id == job.id, Video.language == lang, Video.state == "rendered").first() is not None
            rows = db.query(ShortProductionJob).filter(ShortProductionJob.film_job_id == job.id).all()
            if rendered and rows and not any(r.status in SHORT_ACTIVE or r.status == "failed" for r in rows):          # a finished status without a rendered film is not a film
                ready.append(lang)
        return sorted(ready)

    async def _publish(self, db: Session, run: AutopilotRun, case: Case, languages) -> bool:
        ready = self._plan_ready(db, run, case, languages)
        if not ready:
            return False
        films, shorts, handles, avatar_missing, outfit_missing = self._publish_inputs(db, run, case)
        films = [f for f in films if f.language in ready]
        shorts = [x for x in shorts if x.language in ready]
        for lang in (lang for lang in outfit_missing if lang in ready):
            # O2: the final version needs an outfit chosen for its language; drafts do not.
            S.add_need(run, f"publish:{lang}:choose_outfit", "choose_outfit",
                       f"Needs you: choose outfit ({lang}) in the Autopilot start dialog "
                       "before starting the run.", language=lang)
        for lang in (lang for lang in avatar_missing if lang in ready):
            # Owner decision 2026-10-22 (A3): the autopilot never publishes a film with no
            # approved avatar look for its language; it only ever asks the owner to approve one.
            S.add_need(run, f"publish:{lang}:approve_avatar", "approve_avatar",
                       f"No approved avatar look for {lang}: the selected outfit photo could not "
                       "be prepared for this film.", language=lang)
        signature = {"languages": ready, "films": sorted(f.video_id for f in films), "shorts": sorted(x.short_id for x in shorts)}
        planned_count = S.recall(run, "publish", "queued", 0)
        if S.recall(run, "publish", "signature") != signature:
            planned, skipped = P.plan_requests(films, shorts, handles, utc_now())
            P.store_requests(db, run.id, case.id, planned)           # the dry-run queue is replaced as languages become ready; nothing is ever sent from it
            S.remember(run, "publish", "signature", signature)
            S.remember(run, "publish", "queued", len(planned))
            planned_count = len(planned)
            for item in skipped:
                S.add_need(run, f"publish:{item['short_id']}:{item['platform']}:skipped",
                           "publish_skipped",
                           f"Short {item['short_id']} ({item['language']}) is not queued for "
                           f"{item['platform']}: {item['reason']}", language=item["language"],
                           blocking=False)
        unchosen = [lang for lang in ready if not approved_title(db, case.id, lang)]
        if unchosen:
            S.add_need(run, "publish:all:confirm_titles", "confirm_titles",
                       f"No title is chosen for {', '.join(unchosen)}; the dry run used suggestion 1 as an "
                       "unconfirmed default.", blocking=False)
        S.set_step(run, "publish", "running",
                   f"{planned_count} dry-run requests queued for {', '.join(ready)}; nothing was sent")
        return len(ready) == len(languages)

    def _publish_inputs(self, db: Session, run: AutopilotRun, case: Case
                        ) -> tuple[list[P.FilmInput], list[P.ShortInput],
                                  dict[tuple[str, str], str], list[str], list[str]]:
        from app.documentary import storage
        from app.documentary.production import host_timeline as HT

        job_ids = list(S.film_job_ids(run).values())
        films = []
        avatar_missing = []
        outfit_missing = []
        for video in db.query(Video).filter(Video.job_id.in_(job_ids),
                                            Video.state == "rendered").all():
            if HT.host_required() and video.production_script_id is not None:
                from app.documentary import outfits as OF
                if OF.needs_outfit_choice(db, case.id, video.language) and OF.choose_random(db, case.id, video.language) is None:
                    outfit_missing.append(video.language)
                    continue
                if not HT.avatar_present(db, video.production_script_id):
                    avatar_missing.append(video.language)
                    continue
            titles = live_titles(db, case.id, video.language)
            films.append(P.FilmInput(
                language=video.language, video_id=video.id, file_path=video.file_path or "",
                title=approved_title(db, case.id, video.language) or (titles[0].title if titles else (video.title or "")),
                description=video.youtube_description or "",
                tags=json.loads(video.youtube_tags_json or "[]")))
        shorts = []
        for short in db.query(RenderedShort).filter(RenderedShort.film_job_id.in_(job_ids),
                                                    RenderedShort.status == "done").all():
            files = json.loads(short.files_json or "{}")
            packages = {}
            for platform, rel in (files.get("platforms") or {}).items():
                path = storage.resolve(rel)
                if path is not None and path.exists():
                    packages[platform] = json.loads(path.read_text(encoding="utf-8"))
            shorts.append(P.ShortInput(short_id=short.id, language=short.language,
                                       packages=packages))
        handles = {(c.language, c.platform): c.handle for c in db.query(ChannelSetting).all()}
        return films, shorts, handles, avatar_missing, outfit_missing
