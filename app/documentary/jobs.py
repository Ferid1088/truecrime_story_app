"""One-button documentary pipeline (DocumentaryJob).

Stages (each idempotent — a re-run resumes and reuses what exists):
  research           (from zero) research the case with the search engine
  language_pipeline  (from zero) the language's final text: shared draft, native rewrite,
                     inspection, final (app/language_pipeline)
  final_approval     the owner approved the final version of this language
  blueprint          editorial blueprint for the language's final version
  audio_plan         breaths, music beds/moments, silences
  spoken:<lang>      storyteller version per language
  host_plan          when/why the on-screen host appears (persona)
  film_length        every finished film must run 45–120 min
  mvp_needs          Main Visual Planner: visual requirements per beat from the reveal graph
  mvp_verify         library candidates for each requirement, judged on five separate decisions
  mvp_research       bounded search rounds (1 + 2) for the requirements still unmet
  opening:<lang>     the film's first seconds (hook, context text, music, dark gap): the English opening once, then this language's own, with its voice
  host:<lang>        the host's dialogue, natively per language (starts next to the narration, as soon as the version exists)
  performance:<lang> narrator arc + ElevenLabs v4 audio tags and the punctuation of every sentence (voice director)
  voice:<lang>       narration + music mix (pilot: first N seconds)
  host_voice:<lang>  (Persian: host.avatar_after_voice_approval_languages) the host scenes' voices only, while the owner reviews the narration
  mvp_host:<lang>    every host scene the Host plan placed has its voice and avatar video (Persian: after the narration's voice is approved)
  mvp_direct:<lang>  shot list against this language's real narration timing
  production:<lang>  language-specific timeline
  critique:<lang>    critics + targeted fixes
  mvp_coverage:<lang> coverage measured on the compiled script
  render:<lang>      MP4 (+ subtitles)
  mvp_review:<lang>  the rendered file probed, then held for the owner's decision

Parallel inside one documentary:
  * the spoken versions of all languages and the visual needs together;
  * then the visual chain (research -> check -> plan) next to every
    language's own chain (performance -> voice), and as soon as the
    visual plan exists each language continues on its own (production
    -> critique -> render);
  * shared limits (config: concurrency) pace model calls, ElevenLabs,
    speech-to-text and renders across everything that runs.
A language that fails does not stop the others (job status "partial").
The host is an addition: a failed host stage is recorded but never stops
the film.
Several documentaries run at once up to concurrency.jobs; more wait in
"queued".

mode "pilot" renders the opening `pilot_seconds` of every language;
mode "full" renders the whole film and refuses stories that would run
shorter than documentary.min_film_minutes.

A job belongs to ONE language and starts from that language's approved final
version (job.master_version_id); no language waits for another.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import traceback
import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from app.agents.stages import get_stage_agent
from app.agents.story import stored_sections
from app.core.ai_config import ai_config
from app.core.concurrency import slot
from app.core.policy import PolicyDecision
from app.db.models import (
    Artifact,
    Case,
    DocumentaryJob,
    EditLog,
    Fact,
    ProductionScript,
    StoryVersion,
    VisualPlan,
)
from app.documentary.audio_director import latest_audio_plan
from app.documentary.blueprint import latest_blueprint
from app.documentary.spoken_turns import spoken_turn
from app.utils import ensure_utc, utc_now

log = logging.getLogger(__name__)
_running: dict[int, asyncio.Task] = {}



from app.documentary.pipeline.base import StageRunner  # noqa: E402
from app.documentary.pipeline.errors import (  # noqa: E402,F401
    AwaitingApproval,
    AwaitingOutfit,
    JobCancelled,
    JobPaused,
    LanguageFailed,
    SpokenRejected,
)
from app.services.budget import BudgetStopped  # noqa: E402
from app.services.policy_events import record_decision  # noqa: E402
from app.services.retry_policy import RetryAuditPolicy  # noqa: E402

# ---------------------------------------------------------------------------
# helpers shared with the API
# ---------------------------------------------------------------------------


def latest_spoken(db: Session, master: StoryVersion, language: str,
                  blueprint_id: int | None = None, whole_film: bool = False) -> StoryVersion | None:
    """The newest spoken version. With `whole_film` a pilot's cut (a part of the beats) is skipped: a full run narrates every beat."""
    rows = (db.query(StoryVersion)
            .filter(StoryVersion.case_id == master.case_id, StoryVersion.kind == "spoken",
                    StoryVersion.language == language,
                    StoryVersion.master_version_id == master.id)
            .order_by(StoryVersion.id.desc()).all())
    for v in rows:
        if v.status == "archived":                      # a retired version is never a source again (recovery only)
            continue
        struct = json.loads(v.narrative_structure or "{}")
        if blueprint_id is not None and struct.get("blueprint_id") != blueprint_id:
            continue
        if struct.get("prepared"):       # an older rewrite of the approved text for the voice is never the narration's source
            continue
        if whole_film and struct.get("pilot_beat_ids"):
            continue
        return v
    return None


def film_language_order(languages) -> list[str]:
    """The languages of a job in the order of config documentary.language_order. No language is ever left out: one missing from the order
    goes last (a language that is not in this list gets no film at all)."""
    order = ai_config.documentary.language_order
    return sorted(languages, key=lambda lang: order.index(lang) if lang in order else len(order))


def spoken_version(db: Session, master: StoryVersion, language: str, blueprint_id: int | None, detail: dict | None) -> StoryVersion | None:
    """The spoken version of a language for this run: the one its stage reports, else the latest (a stage that did not run, outside a
    stage-control rerun or kept from an earlier run, reports no version)."""
    version_id = (detail or {}).get("version_id")
    return db.get(StoryVersion, version_id) if version_id else latest_spoken(db, master, language, blueprint_id)


def estimate_film_minutes(version: StoryVersion, audio_plan: dict | None = None) -> float:
    """Speech at the measured narration speed of the language plus the
    planned breaths and music moments."""
    words = len((version.story_text or "").split())
    speech = words / ai_config.documentary.wpm(version.language or "en")
    pauses = 0.0
    if audio_plan:
        pauses = sum(float((pb.get("after") or {}).get("seconds") or 0)
                     for pb in audio_plan.get("beats") or []) / 60
        paras = sum(len([p for p in s["text"].split("\n\n") if p.strip()])
                    for s in stored_sections(version))
        pauses += paras * ai_config.audio_direction.paragraph_breath_ms["normal"] / 60000
    return round(speech + pauses, 1)


def reusable_spoken(saved: dict, pilot_seconds: float, focus_beats: list[str],
                    blueprint: dict) -> bool:
    """May this stored spoken version serve this pilot? The same cut (same seconds and beat
    ids) is reused; and because a pilot that covers every beat narrates the whole film, a
    stored FULL spoken (pilot_beat_ids explicitly None) is the same text and is reused too —
    a pilot that covers only a subset still rewrites."""
    same_cut = (float(saved.get("pilot_seconds") or 0) == float(pilot_seconds)
                and set(saved.get("pilot_beat_ids") or []) == set(focus_beats or []))
    if same_cut:
        return True
    all_beats = {b["id"] for b in blueprint.get("beats") or []}
    covers_everything = bool(all_beats) and all_beats <= set(focus_beats or [])
    return covers_everything and "pilot_beat_ids" in saved and saved["pilot_beat_ids"] is None


def pilot_beats(blueprint: dict, seconds: float) -> list[str]:
    """Beats that fall into the first `seconds` (plus one beat margin)."""
    out, t = [], 0.0
    for b in blueprint.get("beats") or []:
        out.append(b["id"])
        t += (b.get("words") or 0) / ai_config.documentary.wpm("en") * 60
        if t > seconds:
            break
    beats = blueprint.get("beats") or []
    if len(out) < len(beats):
        out.append(beats[len(out)]["id"])
    return out


def render_cap_seconds(blueprint: dict, focus_beats: list[str] | None, pilot_seconds: float,
                       script: dict) -> float | None:
    """How much of a pilot film the renderer keeps. A pilot that covers every beat is the whole
    film: nothing is cut. A shorter pilot keeps its story seconds and, as the host and the logo
    come on top of the story (host.time_accounting "added"), their seconds as well."""
    beat_ids = {b["id"] for b in blueprint.get("beats") or []}
    if beat_ids and beat_ids <= set(focus_beats or []):
        return None
    timeline = script.get("timeline") or {}
    return float(pilot_seconds) + float(timeline.get("host_seconds") or 0.0) + float(
        timeline.get("intro_seconds") or 0.0)


def latest_visual_plan(db: Session, blueprint_id: int) -> VisualPlan | None:
    return (db.query(VisualPlan).filter(VisualPlan.blueprint_id == blueprint_id,
                                        VisualPlan.status != "invalid")
            .order_by(VisualPlan.version.desc()).first())


def latest_production(db: Session, version_id: int) -> ProductionScript | None:
    return (db.query(ProductionScript).filter(ProductionScript.story_version_id == version_id)
            .order_by(ProductionScript.version.desc()).first())


def job_dict(job: DocumentaryJob) -> dict:
    result = json.loads(job.result_json or "{}")
    call_progress = result.get("call_progress")
    if isinstance(call_progress, dict) and call_progress.get("active"):
        started_at = call_progress.get("started_at")
        if isinstance(started_at, str):
            try:
                started = ensure_utc(datetime.fromisoformat(started_at))
                assert started is not None
                call_progress = {
                    **call_progress,
                    "elapsed_seconds": round(
                        max((utc_now() - started).total_seconds(), 0.0), 1
                    ),
                }
                result["call_progress"] = call_progress
            except (TypeError, ValueError):
                pass
    failure = result.get("failure") or {}
    return {
        "id": job.id, "case_id": job.case_id, "final_version_id": job.master_version_id,
        "mode": job.mode, "languages": json.loads(job.languages_json or "[]"),
        "pilot_seconds": job.pilot_seconds, "render_profile": job.render_profile,
        "refresh_visuals": bool(job.refresh_visuals),
        "from_zero": bool(job.from_zero), "target_minutes": job.target_minutes,
        "batch_id": job.batch_id,
        "production_type": job.production_type or "original",
        "follow_up_id": job.follow_up_id, "spoken_version_id": job.spoken_version_id,
        "status": job.status, "stage": job.stage, "progress": round(job.progress or 0, 3),
        "stages": json.loads(job.stages_json or "[]"),
        "result": result, "error": job.error,
        "next_action": failure.get("next_action"),
        "resume_allowed": failure.get("resume_allowed", job.status in ("cancelled", "partial", "interrupted")),
        "resume_disabled_reason": failure.get("resume_disabled_reason"),
        "created_at": job.created_at, "updated_at": job.updated_at,
        "completed_at": job.completed_at,
    }


def plain_failure(error: BaseException | str) -> str:
    text = str(error)
    return re.sub(r"^(?:[A-Za-z_][A-Za-z0-9_]*Error|RuntimeError):\s*", "", text).strip()


def failure_details(message: str, error_code: str | None = None) -> dict:
    if error_code in {"search_no_results", "search_rate_limited"}:
        rate_limited = error_code == "search_rate_limited"
        return {
            "resume_allowed": False,
            "resume_disabled_reason": (
                "Resume is disabled until the Brave Search response or rate-limit condition changes."
            ),
            "next_action": (
                "Wait for the Brave Search rate-limit window to change, then start a new research run."
                if rate_limited else
                "Check Brave Search availability and query results, then start a new research run."
            ),
        }
    if error_code == "awaiting_approval":
        return {
            "resume_allowed": True,
            "resume_disabled_reason": None,
            "next_action": "Approve the final version of this language on the story page, then resume.",
        }
    if error_code == "awaiting_picture_review" or "Awaiting picture review" in message:
        return {
            "resume_allowed": True,
            "resume_disabled_reason": None,
            "next_action": ("Open Review pictures: moments of the film have no picture, video or graphic. Approve "
                            "pictures the planner rejected or was unsure about, then resume."),
        }
    if "Semantic audio review failed" in message:
        return {
            "resume_allowed": True,
            "resume_disabled_reason": None,
            "next_action": ("Blocks of the voice did not pass the listening review after the corrections (semantic_review.json in the "
                            "voice folder lists what was heard). Resuming makes them again; passed blocks are kept."),
        }
    if error_code == "awaiting_reading_review" or "Awaiting reading review" in message:
        return {
            "resume_allowed": True,
            "resume_disabled_reason": None,
            "next_action": "Open the Reading review tab: answer every word in doubt (one list), then resume. Nothing is voiced before.",
        }
    if error_code == "awaiting_voice_review" or "Awaiting voice review" in message:
        return {
            "resume_allowed": True,
            "resume_disabled_reason": None,
            "next_action": "Listen to the narration (the link is in the message), approve it, then resume: nothing is planned or rendered before.",
        }
    if error_code == "awaiting_outfit":
        return {
            "resume_allowed": True,
            "resume_disabled_reason": None,
            "next_action": ("Waiting for outfit selection: choose an outfit for every language "
                            "in the Outfits panel (Run tab), then resume."),
        }
    if error_code == "no_relevant_sources" or message.startswith("No relevant sources found"):
        return {
            "resume_allowed": False,
            "resume_disabled_reason": "Resume is disabled until the case title or research details change.",
            "next_action": "Add a more specific title, aliases, location or incident date, then start a new run.",
        }
    return {
        "resume_allowed": True,
        "resume_disabled_reason": None,
        "next_action": "Review the failed stage and its inputs, then resume if the provider or service is available again.",
    }


def tts_budget_left(paid: dict[str, int], cap: int) -> bool:
    """False when the job's paid narration characters reached the ceiling."""
    return not cap or sum(int(v or 0) for v in paid.values()) < cap


def host_active() -> bool:
    """The host stages (director, writer, critic per language) only run when
    the host can appear: its avatar videos are enabled. Planning a host
    nobody renders costs model calls and changes nothing in the film."""
    return bool(ai_config.host.enabled and ai_config.avatar.enabled)


def plan_stages(languages: list[str], from_zero: bool = False) -> list[dict]:
    host = host_active()
    names = (["research", "language_pipeline"] if from_zero else []) + [
        "final_approval", "blueprint", "audio_plan"] + [f"spoken:{l}" for l in languages] + (
        ["host_plan"] if host else []) + (
        ["chapters"] if ai_config.chapters.enabled else []) + (
        ["naming"] if ai_config.case_naming.generate_in_pipeline else []) + (
        ["tags"] if ai_config.tags_settings().generate_in_pipeline else []) + [
        "film_length", "mvp_needs", "mvp_verify", "mvp_research"]
    for l in languages:
        names += ([f"host:{l}"] if host else []) + [
            f"performance:{l}", f"voice:{l}", f"mvp_host:{l}", f"mvp_direct:{l}", f"mvp_complete:{l}",
            f"mvp_portraits:{l}", f"zoom_maps:{l}", f"production:{l}", f"critique:{l}", f"mvp_coverage:{l}", f"render:{l}", f"mvp_review:{l}"]
    # Shorts are real post-film stages.  They remain pending while the film
    # runs and are claimed only after the documentary job is finished.
    names += ["short_selection"]
    names += [f"short_script:{l}" for l in languages]
    names += [f"short_render:{l}" for l in languages]
    return [{"name": n, "status": "pending", "detail": None} for n in names]


# ---------------------------------------------------------------------------
# pipeline
# ---------------------------------------------------------------------------


class DocumentaryPipeline(StageRunner):
    """One job's run: the stage order lives here, the bookkeeping in StageRunner."""

    # -- run -----------------------------------------------------------------
    async def run(self):
        db, job = self.db, self.job
        case = db.get(Case, job.case_id)
        langs = json.loads(job.languages_json)
        pilot = job.mode == "pilot"
        pilot_seconds = job.pilot_seconds or ai_config.documentary.pilot_seconds
        state: dict = {}

        if job.from_zero:
            await self._stage("research",
                              lambda: research_case(db, case, self._check_cancel, job))
            d = await self._stage("language_pipeline", lambda: write_final(db, case, job, langs))
            if d and d.get("final_version_id"):
                job.master_version_id = d["final_version_id"]
                db.commit()
        if not job.master_version_id:
            raise RuntimeError("No final version for this job.")

        async def final_approval():
            # nothing goes into production before the owner approved this language's
            # final version; other languages are not affected
            final = db.get(StoryVersion, job.master_version_id)
            if final is None or final.kind != "final" or (
                    final.language not in langs and not any(_adapted_from(final, l) for l in langs)):
                raise RuntimeError("The job must start from the final version of its language.")
            if final.approved_at is None:
                raise AwaitingApproval(
                    f"The {final.language} final version (v{final.version}) is not approved yet.")
            return {"final_version_id": final.id, "language": final.language,
                    "approved_by": final.approved_by}

        await self._stage("final_approval", final_approval)
        master = db.get(StoryVersion, job.master_version_id)

        async def blueprint():
            row = latest_blueprint(db, master.id)
            if row and row.status != "invalid" and (
                    not row.story_text_hash or row.story_text_hash == master.text_hash):
                state["bp"] = row
                return {"blueprint_id": row.id, "reused": True}
            # an invalid blueprint is made again (validated each time)
            tries = []
            for _ in range(ai_config.documentary.max_redos + 1):
                row = await get_stage_agent("blueprint").create(db, case, master)
                tries.append(row.status)
                if row.status != "invalid":
                    break
            if row.status == "invalid":
                raise RuntimeError(f"The editorial blueprint stayed invalid after {len(tries)} "
                                   "attempts; see the Blueprint tab.")
            state["bp"] = row
            return {"blueprint_id": row.id, "status": row.status, "attempts": len(tries)}

        await self._stage("blueprint", blueprint)
        state.setdefault("bp", latest_blueprint(db, master.id))
        bp_row = state["bp"]
        bp = json.loads(bp_row.blueprint_json or "{}")

        async def audio_plan():
            row = latest_audio_plan(db, bp_row.id)
            if row:
                return {"audio_plan_id": row.id, "reused": True}
            row = await get_stage_agent("audio_plan").create(db, case, bp_row)
            out = {"audio_plan_id": row.id, "status": row.status}
            if row.status == "invalid":
                out["degraded"] = "audio plan invalid — the film runs without music/sound direction"
            return out

        await self._stage("audio_plan", audio_plan)
        ap_row = latest_audio_plan(db, bp_row.id)
        ap = json.loads(ap_row.plan_json) if ap_row else None
        focus_beats = pilot_beats(bp, pilot_seconds) if pilot else None

        # ---- phase B: spoken versions (all languages) + visual needs ---------
        spoken: dict[str, StoryVersion] = {}
        adaptation = ai_config.audiodrama_settings().film_adaptation
        from app.audiodrama.film_adapt import uses_adaptation

        source_done = asyncio.Event()           # set when the source language's spoken branch has ended: the other languages are adapted from its text

        async def adaptation_of(lang: str):
            from app.audiodrama.film_adapt import FilmAdaptation, adaptation_source

            source = await adaptation_source(langs, spoken, source_done, lambda code: latest_spoken(db, master, code, bp_row.id, whole_film=job.mode == "full"))
            return await FilmAdaptation(db, case.id).adapt(db, case, master, source, lang)

        async def spoken_branch(lang: str):
            async def adapt_spoken():
                row = await adaptation_of(lang)
                return {"version_id": row.id, "status": row.status, "verdict": "approved", "redos": 0, "rejected_before": [], "failures": [],
                        "perspective": {k: (json.loads(row.narrative_structure or "{}").get("perspective") or {}).get(k) for k in ("turns", "open_findings")}}

            async def make_spoken():
                current = latest_spoken(db, master, lang, bp_row.id, whole_film=job.mode == "full")
                if pilot and current is not None:
                    saved = json.loads(current.narrative_structure or "{}")
                    if not reusable_spoken(saved, pilot_seconds, focus_beats, bp):
                        current = None
                history = []

                async def produce(feedback):
                    nonlocal current
                    if current is None or feedback["reasons"]:
                        async with spoken_turn(case.id, lang):
                            current = await get_stage_agent("spoken").create(
                                db, case, master, lang, beat_ids=set(focus_beats or []),
                                pilot_seconds=pilot_seconds if pilot else None)
                    return current

                async def audit(version):
                    gates = json.loads(version.critic_notes or "{}").get(
                        "quality_gates") or {}
                    failures = gates.get("failures", [])
                    if version.status == "needs_revision":
                        history.append({"version_id": version.id, "failures": failures})
                    return {"approved": version.status != "needs_revision",
                            "reasons": failures, "failed_item_ids": [lang]}

                outcome = await RetryAuditPolicy(db, case_id=case.id, language=lang).run_with_audit(
                    produce, audit, ai_config.spoken.max_redos,
                    ai_config.production_policies.retry_policy.spoken_versions,
                    stage="spoken_versions")
                if outcome.status not in ("approved", "degraded"):
                    raise SpokenRejected(
                        f"spoken version not approved after {outcome.attempts - 1} redo(s): "
                        + ", ".join(map(str, outcome.reasons)))
                from app.documentary import film_integrity

                current = film_integrity.ensure_disclosure(db, case, master, current, lang)          # the first thing the narrator says: a true story, some scenes and dialogues reconstructed
                if lang in ai_config.audiodrama_settings().film_perspective.languages:      # owner order 2026-12-09: the film is told by a narrator who hands over to the people who lived it
                    from app.audiodrama.film_perspective import FilmPerspective

                    current = await FilmPerspective(db, case.id).apply(db, case, master, current, lang)
                film_integrity.assert_clean(db, case, current, lang)          # the gate: the disclosure first and no withheld name before its act, in every beat, turn and lead-in
                v = current
                gates = json.loads(v.critic_notes or "{}").get("quality_gates") or {}
                result = {"version_id": v.id, "status": v.status,
                          "verdict": "approved" if outcome.status == "approved" else "degraded",
                          "redos": len(history), "rejected_before": history,
                          "failures": gates.get("failures", []),
                          "perspective": {k: (json.loads(v.narrative_structure or "{}").get("perspective") or {}).get(k) for k in ("turns", "open_findings")}}
                if outcome.status == "degraded":      # written once, as configured: the version goes on with its open findings on record
                    result["degraded"] = "the spoken version has open findings: " + ", ".join(map(str, outcome.reasons))
                return result

            async def given_spoken():
                row = db.get(StoryVersion, job.spoken_version_id)
                meta = json.loads(row.narrative_structure or "{}").get("perspective") or {}
                return {"version_id": row.id, "status": row.status, "verdict": "approved", "redos": 0, "rejected_before": [], "failures": [], "given": True,
                        "perspective": {k: meta.get(k) for k in ("turns", "open_findings")}}

            adapted = uses_adaptation(lang)
            try:
                d = await self._stage(f"spoken:{lang}", given_spoken if job.spoken_version_id else adapt_spoken if adapted else make_spoken)
            except JobCancelled:
                raise
            except Exception as e:
                self.lang_errors[lang] = f"spoken: {type(e).__name__}: {e}"[:400]
                self._skip_language(lang, "spoken version failed")
                return
            finally:
                if lang == adaptation.source_language:
                    source_done.set()
            spoken[lang] = spoken_version(db, master, lang, bp_row.id, d)

        async def mvp_needs():
            from app.documentary.detective import toolkit as TK
            from app.documentary.mvp import pipeline as MVP

            _, toolkit = await TK.stage_toolkit(db, case, bp_row)      # the toolkit makes the graph and its cards first
            row, graph, detail = await MVP.stage_needs(db, case, bp_row)
            if job.mode == "plan":
                MVP.restart_reviews(db, row)          # a new planning run: the owner reviews everything first (the render that follows keeps the reviews)
            state["vp"], state["graph"] = row, graph
            detail["toolkit"] = {"parts": toolkit.parts, "made": toolkit.made, "card_share": toolkit.alternative_share,
                                 "card_kinds": toolkit.kinds_used, "missing_kinds": toolkit.missing_kinds,
                                 "attempts": toolkit.attempts, "repeats": toolkit.repeats, "dropped": toolkit.dropped,
                                 "errors": toolkit.errors}
            if toolkit.enabled and (toolkit.missing_kinds or not toolkit.target_met):
                detail["degraded"] = (
                    f"the toolkit's cards fill {toolkit.alternative_share:.0%} of the film"
                    + (f"; missing: {', '.join(toolkit.missing_kinds)}" if toolkit.missing_kinds else ""))
            return detail

        async def host_plan():
            from app.documentary.host import latest_host_plan

            if not host_active():
                return {"skipped": True, "reason": "host disabled"}
            row = latest_host_plan(db, bp_row.id)
            if row is None:
                row = await get_stage_agent("host").create_plan(db, case, bp_row, master)
            state["host_plan"] = row
            plan = json.loads(row.plan_json or "{}")
            return {"host_plan_id": row.id, "status": row.status,
                    "segments": [f"{s['id']}:{s['position']}"
                                 + (f"@{s['beat_id']}" if s["position"] == "mid" else "")
                                 for s in plan.get("segments") or []],
                    "memory_updates": len(plan.get("memory_updates") or [])}

        await self._parallel([spoken_branch(l) for l in langs]
                             + [self._stage("mvp_needs", mvp_needs),
                                self._optional("host_plan", host_plan)],
                             shared_from=len(langs), shared_count=1)
        if "host_plan" not in state and host_active():
            from app.documentary.host import latest_host_plan

            state["host_plan"] = latest_host_plan(db, bp_row.id)
        ok_langs = [l for l in langs if l in spoken]
        if not ok_langs:
            raise RuntimeError("No language could be told: " + "; ".join(
                f"{l}: {e}" for l, e in self.lang_errors.items()))

        async def chapters():
            # chapter titles, the film title and the timeline labels, in
            # every language, each approved by the chapter auditor
            from app.documentary.chapters import latest_chapter_plan, plan_covers

            if not ai_config.chapters.enabled:
                return {"skipped": True, "reason": "chapters disabled"}
            row = latest_chapter_plan(db, bp_row.id)
            reused = plan_covers(row, ok_langs) and row.status != "no_texts"
            if not reused:
                row = await get_stage_agent("chapters").create(db, case, bp_row, master, ok_langs, spoken)
            plan = json.loads(row.plan_json or "{}")
            audit = json.loads(row.audit_json or "{}")
            left = [f"{x['key']} ({', '.join(x.get('languages') or [x.get('language', '?')])}): "
                    f"{x.get('reason') or ''}"[:160]
                    for x in audit.get("left_out") or []]
            out = {"chapter_plan_id": row.id, "status": row.status, "reused": reused,
                   "chapters": len(plan.get("chapters") or []),
                   "timeline_events": len(plan.get("events") or []), "left_out": left}
            if row.status == "no_texts":
                out["degraded"] = ("no card texts (writer/auditor failed: "
                                   f"{audit.get('error')}) — cards show only numbers and dates")
            elif left:
                out["degraded"] = (f"{len(left)} card text(s) still rejected after the redos "
                                   "were left out")
            return out

        await self._optional("chapters", chapters)

        async def board_plan():
            # the detective board's cards, in every language, written once
            # per blueprint (card selection is deterministic; only the
            # titles need the model)
            from app.documentary.detective_board import latest_board_plan, plan_covers

            if not ai_config.detective_board.enabled:
                return {"skipped": True, "reason": "detective board disabled"}
            row = latest_board_plan(db, bp_row.id)
            reused = plan_covers(row, ok_langs) and row.status != "no_texts"
            if not reused:
                row = await get_stage_agent("board").create(db, case, bp_row, master, ok_langs, spoken)
            plan = json.loads(row.plan_json or "{}")
            out = {"board_plan_id": row.id, "status": row.status, "reused": reused,
                   "cards": len(plan.get("cards") or [])}
            if row.status == "no_texts":
                out["degraded"] = "no card titles (writer failed) — the board does not render"
            return out

        await self._optional("board_plan", board_plan)

        async def naming():
            # title candidates per language (stored data only, no search); a
            # person approves one in the Naming tab
            if not ai_config.case_naming.generate_in_pipeline:
                return {"skipped": True, "reason": "disabled"}
            from app.naming.agent import default_embedder, generate_case_titles
            from app.providers.generation import get_generation_provider

            res = await generate_case_titles(db, case, get_generation_provider(),
                                             default_embedder(), list(ok_langs))
            short = {l: r["short_by"] for l, r in res["languages"].items() if r["short_by"]}
            out = {"title_family_id": res["title_family_id"],
                   "eligible": {l: r["eligible"] for l, r in res["languages"].items()},
                   "approve_in": "Naming tab"}
            if short:
                out["degraded"] = f"fewer than {ai_config.case_naming.candidates_per_language} " \
                                  f"title candidates: {short}"
            return out

        await self._optional("naming", naming)

        async def tags():
            # the YouTube tags of every language, from the case facts (one small call on the cheap model per language, only for a language without
            # up-to-date tags); the owner edits and approves them in the Tags tab
            from app.tags import service as TAGS

            made = await TAGS.generate(db, case, list(ok_langs))
            failed = [l for l in made if TAGS.view(db, case, l)["status"] != "done"]
            out = {"generated": made, "approve_in": "Tags tab"}
            if failed:
                out["degraded"] = f"no tags for: {failed}"
            return out

        if ai_config.tags_settings().generate_in_pipeline:
            await self._optional("tags", tags)

        async def film_length():
            est = {l: estimate_film_minutes(v, ap) for l, v in spoken.items()}
            short = {} if job.case_id in ai_config.documentary.min_film_exempt_case_ids else {l: m for l, m in est.items() if m < ai_config.documentary.min_film_minutes}
            long_ = {l: m for l, m in est.items() if m > ai_config.documentary.max_film_minutes}
            self.result["film_minutes"] = est
            if job.mode == "full" and (short or long_):      # only a film that is rendered must have the length
                raise RuntimeError(
                    f"Film length outside {ai_config.documentary.min_film_minutes:g}–"
                    f"{ai_config.documentary.max_film_minutes:g} min: "
                    + ", ".join(f"{l} {m} min" for l, m in {**short, **long_}.items())
                    + ". Run the language pipeline for a longer (or shorter) final text first.")
            return {"estimated_minutes": est,
                    "warning": (f"Story too short for a {ai_config.documentary.min_film_minutes:g}-"
                                "minute film (a full film only)") if short else None}

        await self._stage("film_length", film_length)

        if state.get("vp") is None:
            # a resumed job skips the finished needs stage; the plan is reused, not planned again
            from app.documentary.mvp import pipeline as MVP

            state["vp"], state["graph"], _ = await MVP.stage_needs(db, case, bp_row)
        vp_row = state["vp"]

        # ---- phase C: the planner's shared chain || each language's chain --
        visual_ready = asyncio.Event()
        visual_state: dict = {}

        async def visual_chain():
            from app.documentary.mvp import pipeline as MVP
            from app.documentary.mvp import reference as REF

            try:
                if REF.is_reference_film(db, vp_row):      # a language other than English uses what the English film approved: nothing is checked or searched
                    async def english_material() -> dict:
                        return {"skipped": True, "reason": "the pictures and videos are the English film's: nothing is checked or searched for this language"}

                    await self._stage("mvp_verify", english_material)
                    await self._stage("mvp_research", english_material)
                else:
                    await self._stage("mvp_verify", lambda: MVP.stage_library_and_verify(db, case, vp_row))
                    await self._stage("mvp_research", lambda: MVP.stage_research(db, case, vp_row))
                visual_state["row"] = vp_row
            except BaseException as e:
                visual_state["error"] = e
                raise
            finally:
                visual_ready.set()

        renders = self.result.setdefault("renders", {})

        class _Shared:  # what the shared stages produced, read by every language chain
            pass

        shared = _Shared()
        shared.case, shared.bp, shared.focus_beats, shared.state = case, bp, focus_beats, state
        shared.pilot, shared.pilot_seconds = pilot, pilot_seconds
        shared.vp_row, shared.visual_ready = vp_row, visual_ready
        shared.visual_state, shared.renders = visual_state, renders
        # Music selection reads usage history written by preceding language
        # renders. Preserve the pre-incremental completion order explicitly.
        shared.languages = film_language_order(ok_langs)
        shared.music_turns = [asyncio.Event() for _ in shared.languages]
        if shared.music_turns:
            shared.music_turns[0].set()
        async def language_chain(lang: str):
            from app.documentary.pipeline.language import LanguageChain

            await LanguageChain(self, lang, spoken[lang], shared).run()

        async def guarded(lang: str):
            await shared.music_turns[shared.languages.index(lang)].wait()
            try:
                await language_chain(lang)
            except JobCancelled:
                raise
            except Exception as e:
                log.exception("documentary job %s: the %s film failed", self.job.id, lang)
                self.lang_errors[lang] = f"{type(e).__name__}: {e}"[:400]
                self._skip_language(lang, str(e))

        await self._parallel([visual_chain()] + [guarded(l) for l in shared.languages], shared_from=0,
                             shared_count=1)
        if self.lang_errors:
            self.result["errors"] = self.lang_errors
            if not renders:
                raise RuntimeError("; ".join(f"{l}: {e}" for l, e in self.lang_errors.items()))
        return self.result

    async def _optional(self, name: str, fn):
        """A stage whose failure is recorded but does not stop the job."""
        try:
            return await self._stage(name, fn)
        except JobCancelled:
            raise
        except Exception as e:
            log.warning("optional stage %s failed: %s", name, e)
            # A cap refusal is an intentional, retryable outcome rather than
            # a provider failure. Keep the persisted reason, but mark this
            # optional stage skipped so a disabled/over-cap host cannot make
            # the otherwise valid film look failed.
            if isinstance(e, BudgetStopped):
                entry = self._entry(name)
                entry["status"] = "skipped"
                entry["detail"] = {"budget_stopped": True, "reason": e.reason}
                entry["error_type"] = type(e).__name__
                self._save()
            from app.documentary.pipeline.base import record_warning

            record_warning(self.result, name, f"{type(e).__name__}: {e}")
            self._save()
            return None


async def research_case(db: Session, case: Case, check_cancel,
                        doc_job: DocumentaryJob | None = None) -> dict:
    """From zero, step 1: research with the configured search engine and
    wait for the facts (skipped when the case already has facts). A
    follow-up film always researches the new developments first."""
    from app.db.models import ResearchJob
    from app.services import research_jobs

    follow_up = doc_job is not None and doc_job.production_type == "follow_up"
    facts = db.query(Fact).filter(Fact.case_id == case.id).count()
    if facts and not follow_up:
        return {"skipped": True, "reason": f"case already has {facts} facts",
                "video_research": await _video_research(db, case)}
    job = (db.query(ResearchJob).filter(ResearchJob.case_id == case.id,
                                        ResearchJob.job_type == "research",
                                        ResearchJob.status.in_(("queued", "running")))
           .order_by(ResearchJob.id.desc()).first())
    # Part 3(e) item 1: VIDEO-FIRST for a genuine from-zero case (no
    # existing/resumable web job, not a follow-up researching new
    # developments — that keeps its own existing order). Video research's
    # claims are promoted into Facts before the web job's query context is
    # built (app.services.research_jobs.start_research_job reads
    # Fact.people_json), and app.services.claims.promote_clusters already
    # unions each promoted Fact's people/locations from its video claims
    # (Part 3(e) item 1's other half) — so this ordering alone is what
    # makes a video's real entities sharpen the web query plan, with no
    # separate entity-passing code needed.
    video_research_result = None
    if job is None and not follow_up:
        video_research_result = await _video_research(db, case)
    if job is None and follow_up:
        from app.lifecycle.followups import start_update_research

        job = await start_update_research(db, case, doc_job.follow_up_id)
    if job is None:
        objective = None
        if doc_job is not None:
            with contextlib.suppress(TypeError, ValueError):
                objective = json.loads(doc_job.result_json or "{}").get("stage_control_prompt")
        job = await research_jobs.start_research_job(db, case, objective=objective)
    waited = 0.0
    while job.status in ("queued", "running"):
        check_cancel()
        await asyncio.sleep(ai_config.limits_settings().research_job.poll_seconds)
        waited += ai_config.limits_settings().research_job.poll_seconds
        job = await research_jobs.poll_job(db, job)
        if waited > ai_config.limits_settings().research_job.max_hours * 3600:
            raise RuntimeError(f"Research job {job.id} did not finish in time.")
    if job.status != "completed":
        raise RuntimeError(f"Research job {job.id} {job.status}: {job.error or ''}"[:400])
    facts = db.query(Fact).filter(Fact.case_id == case.id).count()
    if not facts:
        raise RuntimeError(f"Research job {job.id} completed but no facts were saved for "
                           "the case — check the research job before writing a story.")
    vr = video_research_result if video_research_result is not None else await _video_research(db, case)
    out = {"research_job_id": job.id, "facts": facts, "sources": job.sources_accepted,
           "video_research": vr}
    if vr.get("error"):
        out["degraded"] = "video research failed — the story uses the web evidence only"
    return out


async def _video_research(db: Session, case: Case) -> dict:
    """The transcript layer (captions -> claims -> promoted facts): part of
    a from-zero film, never fatal — the film goes on with the web evidence."""
    if not ai_config.documentary.video_research:
        return {"skipped": True, "reason": "disabled"}
    from app.db.models import Source
    from app.services import research_jobs
    from app.services.video_research import run_video_research

    have = db.query(Source).filter(Source.case_id == case.id,
                                   Source.source_type == "youtube_video").count()
    if have:
        return {"skipped": True, "reason": f"case already has {have} video sources"}
    try:
        job = research_jobs.create_job(db, job_type="video_research", case_id=case.id,
                                       input_data={"case_title": case.canonical_title})
        out = await run_video_research(db, case, job)
        return {"job_id": job.id, "status": job.status, **{k: v for k, v in (out or {}).items()
                                                           if isinstance(v, (int, float, str))}}
    except Exception as e:  # noqa: BLE001
        log.warning("video research for case %s failed: %s", case.id, e)
        return {"error": f"{type(e).__name__}: {e}"[:300]}


async def write_final(db: Session, case: Case, job: DocumentaryJob, languages: list[str]) -> dict:
    """From zero, step 2: the language's final text. A final that exists for the evidence as it is
    now is reused; otherwise the language pipeline runs (it resumes whatever stages it has)."""
    from app.agents.story import current_evidence_fingerprint, stored_evidence_fingerprint
    from app.language_pipeline.orchestrator import LanguagePipeline
    from app.naming.agent import default_embedder

    current = current_evidence_fingerprint(db, case.id)
    existing = (db.query(StoryVersion)
                .filter(StoryVersion.case_id == case.id, StoryVersion.kind == "final",
                        StoryVersion.language == languages[0])
                .order_by(StoryVersion.id.desc()).first())
    if existing is not None and stored_evidence_fingerprint(existing) == current:
        return {"final_version_id": existing.id, "reused": True}

    follow_up = None
    if job.production_type == "follow_up" and job.follow_up_id:
        from app.db.models import FollowUpCandidate
        from app.lifecycle.followups import context as follow_up_context

        candidate = db.get(FollowUpCandidate, job.follow_up_id)
        follow_up = follow_up_context(db, candidate) if candidate else None
    result = await LanguagePipeline(embedder=default_embedder()).run_case(
        case.id, languages, job.target_minutes, follow_up=follow_up)
    outcome = next(l for l in result["languages"] if l["language"] == languages[0])
    if outcome["status"] != "done":
        raise RuntimeError(f"The {languages[0]} final text failed: {outcome['error']}")
    return {"final_version_id": outcome["final_version_id"],
            "draft_version_id": result["draft_version_id"]}


def _load_manifest(case_id: int, version: StoryVersion) -> dict:
    from app.documentary.voice_render import VoiceRenderer

    out = VoiceRenderer().out_dir(case_id, version.language or "en", version.id)
    return json.loads((out / "manifest.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# launching
# ---------------------------------------------------------------------------


def _adapted_from(master: StoryVersion, language: str) -> bool:
    """A language whose spoken text is adapted (config audiodrama.film_adaptation) is made from the source language's final story: that final is the master of its film."""
    from app.audiodrama.film_adapt import uses_adaptation

    return uses_adaptation(language) and master.language == ai_config.audiodrama_settings().film_adaptation.source_language


def _check_given_spoken(db: Session, master: StoryVersion | None, language: str, version_id: int) -> None:
    """A spoken version a job is told to use: a finished spoken text of this film (the job's final story) in the job's language, with its people's turns, that the film gate passes."""
    from app.documentary import film_integrity

    version = db.get(StoryVersion, version_id)
    if master is None:
        raise ValueError("A job that uses a given spoken version needs the final version of its film.")
    if version is None or version.kind != "spoken" or version.language != language or version.case_id != master.case_id or version.master_version_id != master.id:
        raise ValueError(f"Version {version_id} is no spoken version of this film in {language}.")
    if version.status == "archived":
        raise ValueError(f"Spoken version {version_id} is archived.")
    if not (json.loads(version.narrative_structure or "{}").get("perspective") or {}).get("turns"):
        raise ValueError(f"Spoken version {version_id} has no first-person turns: the film needs them.")
    case = db.get(Case, master.case_id)
    film_integrity.assert_clean(db, case, version, language)


def create_job(db: Session, case: Case, master: StoryVersion | None, languages: list[str],
               mode: str, pilot_seconds: float | None, profile: str,
               refresh_visuals: bool = False, from_zero: bool = False,
               target_minutes: float | None = None, batch_id: str | None = None,
               spoken_version_id: int | None = None) -> DocumentaryJob:
    if master is None and not from_zero:
        raise ValueError("A job needs the final version of its language unless it starts from zero.")
    if len(languages) != 1:
        raise ValueError("A documentary job belongs to one language.")
    if master is not None and master.language != languages[0] and not _adapted_from(master, languages[0]):
        raise ValueError("The final version must be in the job's language.")
    if spoken_version_id is not None:
        _check_given_spoken(db, master, languages[0], spoken_version_id)
    effective_target_minutes = (float(pilot_seconds) / 60.0
                                if mode == "pilot" and pilot_seconds else target_minutes)
    job = DocumentaryJob(
        case_id=case.id, master_version_id=master.id if master else None, mode=mode,
        refresh_visuals=refresh_visuals, from_zero=from_zero,
        target_minutes=effective_target_minutes, batch_id=batch_id,
        languages_json=json.dumps(languages), pilot_seconds=pilot_seconds,
        render_profile=profile, status="queued", spoken_version_id=spoken_version_id,
        stages_json=json.dumps(plan_stages(languages, from_zero)),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def prepare_resume(job: DocumentaryJob, *, count_auto_resume: bool = False) -> None:
    """Reset only unfinished stages so a failed job can be queued again safely.

    Completed artifacts stay in place and the idempotent pipeline reuses them.  The
    bounded counter is shared with worker crash recovery so automatic retries cannot
    loop forever.
    """
    stages = json.loads(job.stages_json or "[]")
    for stage in stages:
        if stage.get("status") in ("failed", "running", "blocked"):
            stage["status"] = "pending"
    job.stages_json = json.dumps(stages, ensure_ascii=False)
    job.status = "queued"
    job.worker_id = None
    job.heartbeat_at = None
    job.completed_at = None
    job.error = None
    job.stage = None
    if count_auto_resume:
        job.auto_resumes = (job.auto_resumes or 0) + 1


def new_batch_id() -> str:
    return "b" + uuid.uuid4().hex[:12]


_FIXED_CASE_STATES = ("archived", "rejected", "published")


def status_for_result(result: dict) -> str:
    """Map a finished pipeline result to the persisted job status."""
    if result.get("errors"):
        return "partial"
    if result.get("warnings"):
        return "completed_warnings"
    return "completed"


def _set_case_state(db: Session, case_id: int, state: str) -> None:
    """The case's workflow state follows production: producing while a
    film is made, rendered when one exists, story_ready after a failure."""
    case = db.get(Case, case_id)
    if case is not None and case.status not in _FIXED_CASE_STATES:
        case.status = state
        db.commit()


async def run_job(job_id: int, session_factory=None):
    """Runs one documentary. Waits in "queued" until one of the
    concurrency.jobs slots is free (several documentaries in parallel)."""
    from app.db.base import SessionLocal

    db = (session_factory or SessionLocal)()
    try:
        async with slot("jobs"):
            job = db.get(DocumentaryJob, job_id)
            if job is None:
                raise ValueError(f"documentary job {job_id} not found")
            db.refresh(job)
            if job.status in ("cancelling", "cancelled"):
                job.status = "cancelled"
                job.completed_at = utc_now()
                db.commit()
                return
            job.status = "running"
            job.error = None
            db.commit()
            _set_case_state(db, job.case_id, "producing")
            scope_edit, execution_scope = _stage_control_scope(db, job.id)
            if scope_edit is not None and execution_scope is not None:
                result = json.loads(job.result_json or "{}")
                result["stage_control_prompt"] = scope_edit.instruction_text
                job.result_json = json.dumps(result, ensure_ascii=False)
                db.commit()
            before_snapshot = _artifact_snapshot(db, job.id) if execution_scope else None
            pipeline = DocumentaryPipeline(db, job, execution_scope=execution_scope)
            pipeline_error = None
            result = {}
            try:
                result = await pipeline.run() or {}
                if ai_config.artifacts.shadow_mode:
                    from app.services.artifacts import ArtifactRegistry

                    ArtifactRegistry(db).reconcile(
                        job.case_id, stage_job_id=job.id, repair=True)
                if (scope_edit is not None and execution_scope is not None
                        and scope_edit.status == "applied"):
                    outcome = _finish_stage_control_scope(
                        db, job, scope_edit, execution_scope, before_snapshot or {},
                        pipeline.executed_stage_names, None)
                    if outcome["changed_outside_scope"]:
                        pipeline_error = RuntimeError(
                            "stage-control execution escaped preview scope: "
                            + ", ".join(outcome["changed_outside_scope"]))
                # Equivalent to completed_with_warnings, within the existing
                # DocumentaryJob.status String(20) column.
                if pipeline_error is not None:
                    raise pipeline_error
                job.status = status_for_result(result or {})
                # The long film is complete at this boundary. Shorts are
                # post-film work and must not hold the film's progress at a
                # partial value while their isolated worker runs.
                job.progress = 1.0
                _set_case_state(db, job.case_id,
                                "rendered" if (result or {}).get("renders") else "story_ready")
                if job.status == "partial":
                    job.error = "; ".join(f"{l}: {e}" for l, e in result["errors"].items())[:1000]
            except JobCancelled:
                if (scope_edit is not None and execution_scope is not None
                        and scope_edit.status == "applied"):
                    db.rollback()
                    job = db.get(DocumentaryJob, job_id)
                    assert job is not None
                    _finish_stage_control_scope(
                        db, job, scope_edit, execution_scope, before_snapshot or {},
                        getattr(pipeline, "executed_stage_names", []), "cancelled")
                job.status = "cancelled"
                _set_case_state(db, job.case_id, "story_ready")
            except JobPaused:
                # held at a step boundary: stages keep their results, the job waits in
                # "paused" until the case control resumes it (resume re-queues it)
                db.rollback()
                job = db.get(DocumentaryJob, job_id)
                assert job is not None
                job.status = "paused"
                job.error = "paused by owner"
            except BudgetStopped as e:
                db.rollback()
                job = db.get(DocumentaryJob, job_id)
                assert job is not None
                if (scope_edit is not None and execution_scope is not None
                        and scope_edit.status == "applied"):
                    _finish_stage_control_scope(
                        db, job, scope_edit, execution_scope, before_snapshot or {},
                        getattr(pipeline, "executed_stage_names", []), e.reason)
                    job = db.get(DocumentaryJob, job_id)
                    assert job is not None
                case = db.get(Case, job.case_id)
                if case is not None:
                    case.status = "budget stopped"
                    case.budget_stop_reason = e.reason[:1000]
                job.status = "failed"
                job.error = plain_failure(e.reason)[:1000]
                result = json.loads(job.result_json or "{}")
                result["budget_stopped"] = {"stage": e.stage, "reason": e.reason}
                result["failure"] = {**failure_details(job.error, "budget_stopped"), "reason": job.error}
                job.result_json = json.dumps(result, ensure_ascii=False)
            except Exception as e:  # recorded on the job, visible in the UI
                log.error("documentary job %s failed: %s", job_id, traceback.format_exc())
                db.rollback()
                job = db.get(DocumentaryJob, job_id)
                assert job is not None
                if (scope_edit is not None and execution_scope is not None
                        and scope_edit.status == "applied"):
                    _finish_stage_control_scope(
                        db, job, scope_edit, execution_scope, before_snapshot or {},
                        getattr(pipeline, "executed_stage_names", []), str(e))
                    job = db.get(DocumentaryJob, job_id)
                    assert job is not None
                _set_case_state(db, job.case_id, "story_ready")
                job.status = "failed"
                job.error = plain_failure(e)[:1000]
                result = json.loads(job.result_json or "{}")
                result["failure"] = {**failure_details(
                    job.error, "awaiting_approval" if isinstance(e, AwaitingApproval)
                    else "awaiting_outfit" if isinstance(e, AwaitingOutfit) else None),
                    "reason": job.error}
                job.result_json = json.dumps(result, ensure_ascii=False)
            from app.services.cost_model import estimate_vs_actual_report

            # Persist the per-case estimate-vs-actual ledger for this run
            # before the UI sees the terminal job state.
            result = result or json.loads(job.result_json or "{}")
            result["cost_report"] = estimate_vs_actual_report(db, job)
            job.result_json = json.dumps(result, ensure_ascii=False, default=str)
            job.stage = None
            job.completed_at = utc_now()
            job.updated_at = utc_now()
            db.commit()
            if job.status in ("completed", "completed_warnings"):
                from app.services import english_hold

                english_hold.trip(db, job.case_id, job.id, json.loads(job.languages_json or "[]"))          # the owner's one-time hold: this film is the one he wants to watch first
            # Post-film Shorts are durable queue work with their own error
            # boundary.  A failure here must never alter the completed film.
            if job.status in ("completed", "completed_warnings"):
                try:
                    from app.shortform.pipeline import enqueue_for_finished_job
                    enqueue_for_finished_job(db, job.id)
                except Exception:  # noqa: BLE001
                    log.exception("could not enqueue isolated Shorts job %s", job.id)
    finally:
        db.close()
        _running.pop(job_id, None)


def _stage_control_scope(db: Session, job_id: int) -> tuple[EditLog | None, dict | None]:
    """Load the one applied preview that authorizes this queued run."""
    for edit in db.query(EditLog).filter(EditLog.status == "applied").order_by(EditLog.id.desc()):
        try:
            payload = json.loads(edit.scope_preview_json or "{}")
            result = json.loads(edit.result_json or "{}")
        except (TypeError, ValueError):
            continue
        if payload.get("job_id") == job_id and result.get("status") == "queued":
            payload["prompt"] = edit.instruction_text
            return edit, payload
    return None, None


def _artifact_snapshot(db: Session, job_id: int) -> dict[str, dict]:
    return {
        row.id: {name: getattr(row, name) for name in (
            "input_hash", "output_hash", "output_ref", "status", "version", "scope_json")}
        for row in db.query(Artifact).filter(Artifact.stage_job_id == job_id).all()
    }


def _finish_stage_control_scope(db: Session, job: DocumentaryJob, edit: EditLog,
                                payload: dict, before: dict, executed_stages: list[str],
                                error: str | None) -> dict:
    after = _artifact_snapshot(db, job.id)
    previewed = set(payload.get("artifact_ids", []))
    changed = {artifact_id for artifact_id in set(before) | set(after)
               if before.get(artifact_id) != after.get(artifact_id)}
    outside = sorted(changed - previewed)
    # "executed" describes the artifacts belonging to stages that actually
    # ran, not only artifacts whose hash happened to change.  This makes the
    # audit useful for redo correctness and keeps it equal to the previewed
    # scope for a fully scoped run.
    executed_stage_names = set(executed_stages)
    executed = set(changed & previewed)
    for artifact_id, snapshot in after.items():
        try:
            detail = json.loads(snapshot.get("scope_json") or "{}")
        except (TypeError, ValueError):
            detail = {}
        stage = detail.get("stage")
        language = detail.get("language")
        name = f"{stage}:{language}" if language else stage
        if name in executed_stage_names and artifact_id in previewed:
            executed.add(artifact_id)
    inside = sorted(executed)
    result = json.loads(edit.result_json or "{}")
    result.update({
        "status": "failed" if error or outside else "completed",
        "previewed_artifact_ids": sorted(previewed),
        "executed_artifact_ids": inside,
        "executed_stage_names": sorted(executed_stage_names),
        "changed_outside_scope": outside,
        **({"error": error} if error else {}),
    })
    edit.result_json = json.dumps(result, ensure_ascii=False, sort_keys=True)
    edit.status = "failed" if error or outside else "completed"
    reason = ("changed artifacts outside preview scope" if outside else
              error or "stage-control scope completed")
    record_decision(
        db,
        PolicyDecision(policy="stage_control",
                       decision="blocked" if outside else ("failed" if error else "applied"),
                       reason=reason, rule_id="STAGE_CONTROL_SCOPE_CHECKED",
                       severity="error" if outside or error else "info",
                       recoverable=True, actions=("review",),
                       context={"preview_id": edit.id,
                                "previewed_artifact_ids": sorted(previewed),
                                "executed_artifact_ids": inside,
                                "changed_outside_scope": outside}),
        case_id=job.case_id, production_id=job.id,
    )
    db.commit()
    return result


def launch(job_id: int) -> None:
    """Start a queued job. With an external worker (TRUECRIME_JOB_RUNNER=external) the API only queues it:
    the worker picks it up, so restarting the API never stops a running film."""
    from app.core.config import settings

    if settings.job_runner == "external":
        return
    _running[job_id] = asyncio.create_task(run_job(job_id))


def scheduler_status(db: Session) -> dict:
    """What runs now and what waits (several documentaries in parallel)."""
    from app.core.concurrency import usage

    active = (db.query(DocumentaryJob)
              .filter(DocumentaryJob.status.in_(("queued", "running", "cancelling")))
              .order_by(DocumentaryJob.id).all())
    return {
        "max_parallel_jobs": ai_config.concurrency.jobs,
        "running": [job_dict(j) for j in active if j.status != "queued"],
        "queued": [job_dict(j) for j in active if j.status == "queued"],
        "limits": usage(),
    }
