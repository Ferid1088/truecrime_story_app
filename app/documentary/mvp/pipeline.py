"""The Main Visual Planner's stages as the documentary job runs them. Shared stages (graph, needs, library,
verification, research) run once per blueprint; direction, coverage and owner review run per language,
against that language's real narration timing."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.core.concurrency import limit_size
from app.db.models import (
    Case,
    EditorialBlueprint,
    MvpCandidate,
    NarrationUnit,
    MvpRequirement,
    RevealGraph,
    VisualAsset,
    VisualPlan,
)
from app.documentary import names as NS
from app.documentary.mvp import reference as REF
from app.documentary.production import preflight as PF
from app.documentary.detective import buildable as BD
from app.documentary.detective import timeline as TL
from app.documentary.detective import toolkit as TK
from app.documentary.mvp import clip_edges as CE
from app.documentary.mvp import coverage as CV
from app.documentary.drawing import plan as DP
from app.documentary.drawing import portraits as DRP
from app.documentary.mvp import describe as DS
from app.documentary.mvp import people as PE
from app.documentary.mvp import direct as DR
from app.documentary.mvp import duplicates as DUP
from app.documentary.mvp import evidence as EV
from app.documentary.mvp.must_use import place_must_use
from app.documentary.mvp import moments as MC
from app.documentary.mvp import needs as ND
from app.documentary.mvp import overlays as OV
from app.documentary.mvp import research as RS
from app.documentary.mvp import review as RV
from app.documentary.mvp import timing as TM
from app.documentary.mvp import topical as TP
from app.documentary.mvp import verify as VF
from app.documentary.mvp import owner_photos as OP
from app.documentary.mvp.library import build_candidates, build_gap_candidates
from app.documentary.visual_selection import fill as VSF
from app.services.budget import BudgetService

log = logging.getLogger(__name__)
WORDS_PER_SECOND = 2.6


def estimated_seconds(blueprint: dict) -> dict[str, float]:
    return {b["id"]: float(b.get("words") or 0) / WORDS_PER_SECOND for b in blueprint.get("beats") or []}


def entities_with_dossiers(db: Session, case: Case, requirements: dict) -> list[dict]:
    from app.documentary.visuals.dossier import merge_into_entities

    return merge_into_entities(db, case, list(requirements.get("entities") or []))


async def stage_needs(db: Session, case: Case, bp_row: EditorialBlueprint,
                      replan: bool = False) -> tuple[VisualPlan, RevealGraph, dict]:
    graph = TK.graph_of(db, bp_row)
    blueprint = json.loads(bp_row.blueprint_json or "{}")
    units = db.query(NarrationUnit).filter_by(graph_id=graph.id).order_by(NarrationUnit.story_order).all()
    cards = BD.placed_card_seconds_by_beat(BD.planned_timeline(db, graph.id, case.language, units))   # fixed cards
    free = {b: max(seconds - cards.get(b, 0.0), 0.0) for b, seconds in estimated_seconds(blueprint).items()}
    plan = await ND.plan_needs(db, case, bp_row, graph, free, replan=replan)
    if plan.status == "invalid":
        raise RuntimeError("The Main Visual Planner produced no valid visual needs; see the plan's validation.")
    report = json.loads(plan.validation_json)["requirements"]
    return plan, graph, {"visual_plan_id": plan.id, "reveal_graph_id": graph.id,
                         "graph_nodes": len(graph.nodes), "entities": report["entities"],
                         "beats_with_needs": report["beats_with_needs"],
                         "warnings": len(report["warnings"])}


def requirements_of(plan: VisualPlan) -> dict:
    return json.loads(plan.requirements_json or "{}")


async def verify_pending(db: Session, case: Case, plan: VisualPlan, requirements: dict) -> dict:
    """Judge every candidate that has no final verdict yet (pending or a transient failure), one vision
    call per picture, stopping cleanly if the case's spend reached its cap."""

    pack, _ = ND.build_pack(db, case.id)
    facts = pack["facts"]
    entities = entities_with_dossiers(db, case, requirements)
    rows = (db.query(MvpCandidate, MvpRequirement)
            .join(MvpRequirement, MvpRequirement.id == MvpCandidate.requirement_id)
            .filter(MvpRequirement.visual_plan_id == plan.id,
                    MvpCandidate.final_status.in_(("pending", "transient_failure"))).all())
    by_asset: dict[int, list[tuple[MvpCandidate, MvpRequirement]]] = {}
    for cand, req in rows:
        by_asset.setdefault(cand.visual_asset_id, []).append((cand, req))
    stats = {"assets": len(by_asset), "judged": 0, "budget_stopped": False}
    money = BudgetService(db)
    # only this many pictures are in flight, so a call's timeout never includes waiting for a slot; the
    # provider's own vision slot is a different semaphore and is never held by this stage
    in_flight = asyncio.Semaphore(limit_size("vision"))

    async def one(asset_id: int, items):
        async with in_flight:
            if stats["budget_stopped"]:
                return
            snap = money.snapshot(case.id)
            if snap.spent_eur >= snap.cap_eur - 1e-9:
                stats["budget_stopped"] = True
                return
            asset = db.get(VisualAsset, asset_id)
            await VF.verify_asset(db, case, asset, items, entities, facts)
            stats["judged"] += 1

    await asyncio.gather(*(one(a, items) for a, items in by_asset.items()))
    stats["sync"] = VF.sync_asset_status(db, case.id)
    stats["by_status"] = {s: db.query(MvpCandidate).join(
        MvpRequirement, MvpRequirement.id == MvpCandidate.requirement_id).filter(
        MvpRequirement.visual_plan_id == plan.id, MvpCandidate.final_status == s).count()
        for s in ("approved", "rejected", "needs_review", "pending", "transient_failure")}
    return stats


async def stage_library_and_verify(db: Session, case: Case, plan: VisualPlan) -> dict:
    requirements = requirements_of(plan)
    built = build_candidates(db, plan, requirements)
    owner = await OP.attach(db, case, plan, entities_with_dossiers(db, case, requirements))      # the owner's own photos are approved
    released = VF.release_watermark_blocks(db, case.id)       # verdicts of the old watermark rule
    from app.documentary.visual_selection import gates

    refused_videos = gates.reject_unrelated_videos(db, case.id, entities_with_dossiers(db, case, requirements))      # a video that is not provably about the case is never in a film
    verified = await verify_pending(db, case, plan, requirements)
    return {**built, **verified, "owner_photos": owner, "watermark_blocks_released": released, "unrelated_videos_refused": len(refused_videos)}


async def stage_research(db: Session, case: Case, plan: VisualPlan) -> dict:
    from app.agents.visual_research import VisualResearchAgent

    requirements = requirements_of(plan)

    async def research(db_, case_, items):
        return await VisualResearchAgent().run(db_, case_, items)

    async def verify(db_, case_, plan_, reqs):
        return await verify_pending(db_, case_, plan_, reqs)

    report = await RS.research_unmet(db, case, plan, requirements, research, verify)
    report["duplicates"] = DUP.filter_duplicates(db, plan)       # the same picture found twice is kept once
    if report["duplicates"]["moved"]:
        report["duplicates"]["verified"] = await verify_pending(db, case, plan, requirements)
    report["shortage_ids"] = [r.requirement_key for r in db.query(MvpRequirement).filter_by(
        visual_plan_id=plan.id, status="shortage")]
    return report


def language_plan(db: Session, needs_plan: VisualPlan, language: str) -> VisualPlan:
    """The language's own plan row (its shot list follows its own narration timing); the requirements,
    candidates and verdicts stay on the shared needs plan."""
    rows = db.query(VisualPlan).filter(VisualPlan.blueprint_id == needs_plan.blueprint_id).all()
    for row in rows:
        mvp = json.loads(row.validation_json or "{}").get("mvp") or {}
        if mvp.get("language") == language and mvp.get("needs_plan_id") == needs_plan.id:
            return row
    row = VisualPlan(case_id=needs_plan.case_id, blueprint_id=needs_plan.blueprint_id,
                     version=len(rows) + 1, status="requirements",
                     requirements_json=needs_plan.requirements_json,
                     validation_json=json.dumps({"mvp": {"language": language, "needs_plan_id": needs_plan.id,
                                                          "reveal_graph_id": json.loads(
                                                              needs_plan.validation_json)["mvp"].get(
                                                              "reveal_graph_id")}}))
    db.add(row)
    db.commit()
    return row


def reference_sequence(db: Session, needs_plan: VisualPlan, language: str) -> dict[str, list[str]] | None:
    """The pictures and clips of the English film, beat by beat in their order, for a language that shows the same
    material: None for English itself or while no English film has been planned."""
    if language == "en":
        return None
    rows = db.query(VisualPlan).filter(VisualPlan.blueprint_id == needs_plan.blueprint_id).all()
    english = next((r for r in rows if (json.loads(r.validation_json or "{}").get("mvp") or {}).get("language") == "en"
                    and (json.loads(r.validation_json or "{}").get("mvp") or {}).get("needs_plan_id") == needs_plan.id
                    and (json.loads(r.plan_json or "{}").get("beats"))), None)
    if english is None:
        return None
    return {b["beat_id"]: [s["asset_id"] for s in b["shots"] if s.get("asset_id") and not s.get("gap")]
            for b in json.loads(english.plan_json)["beats"]}


def host_required() -> bool:
    """The host is part of every film (host.required_for_film) whenever it can appear at all."""
    from app.documentary.production.host_timeline import host_required as required

    return required()


async def stage_host(db: Session, case: Case, version, language: str, until: str = "avatar") -> dict:
    """The planner's host stage: every scene the Host plan placed has its voice and its avatar video
    BEFORE the film is directed and rendered. The Host text, position, outfit and direction stay the
    Host system's; this stage only makes sure its planned appearances exist as media, and fails the
    film (resumable) if one cannot be produced. `until="voice"` makes only the voices (the host of a language whose avatar videos wait for the owner's
    approval of the voices, config host.avatar_after_voice_approval_languages); the videos are made by the later `until="avatar"` run."""
    from app.agents.stage_director import StageDirector
    from app.db.models import HostScene
    from app.documentary.host import HostDirector, latest_host_segments
    from app.documentary.host_scenes import run_scene
    from app.documentary.production import host_timeline as HT

    if not host_required():
        return {"skipped": True, "reason": "host or avatar disabled"}
    seg = latest_host_segments(db, version.id)
    if seg is None:
        raise RuntimeError("The Host plan has no segments for this film; the host is required.")
    scenes = db.query(HostScene).filter(HostScene.host_segments_id == seg.id).order_by(HostScene.id).all()
    if not scenes:
        raise RuntimeError("The Host segments have no planned scenes; the host is required.")
    if until == "voice":
        voiced = [s.id for s in scenes if s.voice_path]
        for scene in scenes:
            if not scene.voice_path:
                await run_scene(db, scene, "voice", retimer=HostDirector().retime_scene)
        return {"voice_only": True, "scenes": len(scenes), "already_voiced": len(voiced), "voiced_now": len(scenes) - len(voiced)}
    ready = {i["scene_id"] for i in HT.host_items(db, version)}
    produced: list[int] = []
    for scene in scenes:
        if scene.id in ready:
            continue
        await run_scene(db, scene, "avatar", retimer=HostDirector().retime_scene,
                        director=StageDirector().direct)
        produced.append(scene.id)
    items = HT.host_items(db, version)
    if len(items) < len(scenes):
        missing = sorted({s.id for s in scenes} - {i["scene_id"] for i in items})
        raise RuntimeError(f"Host scene(s) {missing} have no verified avatar video yet.")
    return {"scenes": len(scenes), "already_ready": len(ready), "produced": produced,
            "positions": [f"{i['position']}@{i['beat_id'] or '-'}" for i in items],
            "host_seconds": round(sum(i["seconds"] for i in items), 1)}


def case_region(case: Case) -> str | None:
    """The last two parts of the case's location ("Ohio, United States"): appended to a place that is
    named alone, so the geocoder resolves it near the case and not to a namesake elsewhere."""
    parts = [p.strip() for p in (case.location or "").split(",") if p.strip()]
    return ", ".join(parts[-2:]) if len(parts) >= 2 else None


async def scan_overlays(db: Session, case: Case, needs_plan: VisualPlan) -> dict:
    """Every approved picture and clip of the film is scanned for other people's logos, watermarks and caption
    strips (mvp/overlays.py): the film shows the part free of them, and what cannot be cut free is rejected."""
    if not ai_config.mvp().overlays.enabled:
        return {"enabled": False}
    seen: set[int] = set()
    assets = []
    for group in DR.approved_items(db, needs_plan).values():
        for item in group:
            if item.asset.id not in seen:
                seen.add(item.asset.id)
                assets.append(item.asset)
    scanner = OV.OverlayScanner(db, case)
    out = await scanner.run(assets)
    out.update(calls=scanner.calls, errors=scanner.errors[:10], stopped_for_budget=scanner.stopped_for_budget)
    return out


async def label_timing(db: Session, case: Case, needs_plan: VisualPlan, bp_row: EditorialBlueprint) -> dict:
    """Every approved picture and clip gets the story phase it shows and the first beat that tells of it
    (mvp/timing.py), so none is shown before the story has got there."""
    if not ai_config.mvp().timing.enabled:
        return {"enabled": False}
    seen: set[int] = set()
    assets = []
    for group in DR.approved_items(db, needs_plan).values():
        for item in group:
            if item.asset.id not in seen:
                seen.add(item.asset.id)
                assets.append(item.asset)
    classifier = TM.TimingClassifier(db, case, json.loads(bp_row.blueprint_json or "{}"))
    out = await classifier.run(assets)
    out.update(calls=classifier.calls, errors=classifier.errors[:5], stopped_for_budget=classifier.stopped_for_budget)
    return out


async def stage_direct(db: Session, case: Case, needs_plan: VisualPlan, bp_row: EditorialBlueprint,
                       manifest: dict, language: str, use_agent: bool = True) -> tuple[VisualPlan, dict]:
    target = language_plan(db, needs_plan, language)
    RV.supersede(db, case.id, language)
    blueprint = json.loads(bp_row.blueprint_json or "{}")
    beats = {b["id"]: {"beat_id": b["id"], "purpose": b.get("purpose"), "summary": b.get("summary"),
                       "human_focus": b.get("human_focus")} for b in blueprint.get("beats") or []}
    order = {b["id"]: i for i, b in enumerate(blueprint.get("beats") or [])}
    graph_id = json.loads(needs_plan.validation_json)["mvp"].get("reveal_graph_id")

    async def director(case_, beat, slots, pool):
        return await DR.model_director(case_, beat, slots, pool, db)

    requirements = requirements_of(needs_plan)
    overlays = await scan_overlays(db, case, needs_plan)      # first the marks: cut away, or the picture is out
    timing = await label_timing(db, case, needs_plan, bp_row)  # then what is left is labelled for its place in the story
    described = await DS.describe_approved(db, case, DS.approved_assets(db, needs_plan) + DS.portrait_assets(db, case.id, needs_plan),
                                           entities_with_dossiers(db, case, requirements))   # and what each approved one shows
    windows = DR.beat_windows(manifest)
    every_entity = entities_with_dossiers(db, case, requirements)
    name_forms = await NS.ensure(db, case, language, manifest["timeline"].get("sentences") or [], every_entity)   # how this language writes the names
    inspection = await PE.inspect(                                     # before the plan: who is named first, and which photos of them are no spoiler
        db, case, needs_plan, language, manifest["timeline"].get("sentences") or [],
        [e for e in every_entity if e.get("type") == "person"], DR.approved_items(db, needs_plan),
        lambda t: next((w["beat_id"] for w in windows if w["start"] <= t < w["end"]), None), graph_id, order,
        NS.load(db, case.id, language))
    sequence = reference_sequence(db, needs_plan, language)       # other languages show the English film's material
    timeline = TL.timeline_for(db, graph_id, manifest, language)   # the toolkit's fixed cards
    region = case_region(case)
    async def direct(matches=None, last: bool = False) -> dict:
        return await DR.direct_film(db, case, needs_plan, manifest, graph_id, order, beats,
                                    director if use_agent else None, target, None, region, matches,
                                    cover_last=last, timeline=timeline, sequence=sequence, person_hints=inspection.rows)

    report = await direct()
    for _ in range(0 if REF.is_reference_film(db, needs_plan) else ai_config.mvp().topup.passes):     # no new candidates for a language other than English
        if not report["gaps"]:
            break
        made = build_gap_candidates(db, needs_plan, requirements, {g["beat"] for g in report["gaps"]})
        if not made["created"]:
            break
        verified = await verify_pending(db, case, needs_plan, requirements)
        report = await direct()
        report["topup"] = {**made, "judged": verified["judged"]}
    if report["gaps"] and ai_config.mvp().moments.enabled and not REF.is_reference_film(db, needs_plan):      # no new clips are cut for another language
        used = {s["asset_id"] for b in json.loads(target.plan_json or "{}").get("beats") or []
                for s in b["shots"] if s.get("asset_id")}
        moments = await MC.MomentCutter(db, case, needs_plan.id, language).run(report["gaps"], used)
        if moments["approved"]:
            overlays = await scan_overlays(db, case, needs_plan)
            timing = await label_timing(db, case, needs_plan, bp_row)
            report = await direct()
        report["moments"] = moments
    matches = None
    if report["gaps"] and ai_config.mvp().topical.enabled:
        matcher = TP.TopicMatcher(db, case, needs_plan)
        matches = await matcher.run(report["gaps"], TP.catalog_of(DR.approved_items(db, needs_plan)))
        if matches:
            kept_before = {k: report[k] for k in ("moments",) if k in report}
            report = await direct(matches)
            report.update(kept_before)
        report["topical"] = {"moments_matched": len(matches), "calls": matcher.calls, "errors": matcher.errors}
    if report["gaps"] and not REF.is_reference_film(db, needs_plan):      # what no source can fill gets a generated situation picture (visual selection), before any picture is repeated
        filled = await VSF.fill_gaps(db, case, needs_plan, bp_row, report["gaps"])
        if filled.get("generated") or filled.get("reused"):
            overlays = await scan_overlays(db, case, needs_plan)
            timing = await label_timing(db, case, needs_plan, bp_row)
            described = await DS.describe_approved(db, case, DS.approved_assets(db, needs_plan) + DS.portrait_assets(db, case.id, needs_plan), every_entity)
            kept_before = {k: report[k] for k in ("moments", "topical") if k in report}
            report = await direct(matches)
            report.update(kept_before)
        report["visual_selection"] = filled
    if report["gaps"] and DR.cover_approved(needs_plan):    # the very last resort, after every other source was tried
        kept_before = {k: report[k] for k in ("moments", "topical", "visual_selection") if k in report}
        report = await direct(matches, last=True)
        report.update(kept_before)
    report["overlays"], report["timing"], report["described"] = overlays, timing, described
    report["name_forms"] = name_forms
    report["people"] = {"with_photos": len({h["entity_key"] for h in inspection.rows}), "photos": len(inspection.rows),
                        "without_photo": inspection.without}
    report["must_use"] = ({"skipped": "the pictures are the English film's"} if REF.is_reference_film(db, needs_plan)
                          else place_must_use(db, case.id, needs_plan, target))
    kept = {k: report[k] for k in ("moments", "topical", "visual_selection", "overlays", "timing", "described", "people", "must_use") if k in report}
    if kept:                   # what the extra passes did stays with the plan (the report above is the plan's own)
        validation = json.loads(target.validation_json or "{}")
        validation.setdefault("plan", {}).update(kept)
        target.validation_json = json.dumps(validation, ensure_ascii=False)
        db.commit()
    from app.documentary.visuals.generated import materialize

    report["graphics"] = await materialize(db, case, target)
    report["graphics_localized"] = await EV.localize_graphics(db, case, target, language)
    return target, report


def request_review(db: Session, needs_plan: VisualPlan) -> None:
    """The run stops for the owner's picture review: when it is resumed, the last planning round may cover what is still
    bare from the neighbouring pictures (the owner can withdraw that in the review)."""
    validation = json.loads(needs_plan.validation_json or "{}")
    mvp = validation.setdefault("mvp", {})
    mvp["reviews"] = int(mvp.get("reviews") or 0) + 1
    needs_plan.validation_json = json.dumps(validation, ensure_ascii=False)
    db.commit()


def restart_reviews(db: Session, needs_plan: VisualPlan) -> None:
    """A new run starts with the owner's review 1 again: the reviews of an earlier run do not count for it."""
    validation = json.loads(needs_plan.validation_json or "{}")
    validation.setdefault("mvp", {})["reviews"] = 0
    needs_plan.validation_json = json.dumps(validation, ensure_ascii=False)
    db.commit()


def stage_owner_attention(db: Session, needs_plan: VisualPlan, language: str) -> None:
    """Review 1 is the owner's one approval of the case's pictures and videos (`visual_gate`), made once before any film is
    directed: a language's plan counts it and never stops for the owner again."""
    if DR.reviews_done(needs_plan) < 1:
        request_review(db, needs_plan)


def cut_items(db: Session, needs_plan: VisualPlan) -> list[MvpCandidate]:
    """The approved pictures and clips that are trimmed or cut for the film (a part of the picture cut away, or the start
    or end of a clip), one candidate for each: what the owner looks at in review 2."""
    seen: set[int] = set()
    out = []
    for cand in (db.query(MvpCandidate).join(MvpRequirement, MvpRequirement.id == MvpCandidate.requirement_id)
                 .filter(MvpRequirement.visual_plan_id == needs_plan.id, MvpCandidate.final_status == "approved")):
        if cand.visual_asset_id in seen:
            continue
        asset = db.get(VisualAsset, cand.visual_asset_id)
        view = OV.cut_view(asset)
        if view and (view.get("crop") or view.get("marks")) or (asset.asset_type == "video" and CE.trimmed(asset)):
            seen.add(cand.visual_asset_id)
            out.append(cand)
    return out


async def stage_cut(db: Session, case: Case, needs_plan: VisualPlan, bp_row: EditorialBlueprint, language: str) -> dict:
    """Trim and cut what needs it and check it again (an item that cannot be made usable is taken out by the inspector, the
    only one allowed to change an owner's decision). The owner is not asked again: the case's one picture approval stands."""
    overlays = await scan_overlays(db, case, needs_plan)
    timing = await label_timing(db, case, needs_plan, bp_row)
    return {"overlays": overlays, "timing": timing, "cut_items": len(cut_items(db, needs_plan))}


def stage_portraits(db: Session, case: Case, plan_row: VisualPlan, manifest: dict, language: str) -> dict:
    """No film without the pencil drawing, and no gap of the film without a portrait: every gap of eight seconds or more (a shorter one is covered by the neighbouring pictures) must have a
    photo (of the ones the owner chose, in priority order) that may be shown there without giving the story away. When one has not,
    the run stops here, before anything is rendered, and tells the owner what to do (Monitoring shows it with a button to the review)."""
    from app.documentary.pipeline.errors import AwaitingPortrait

    sentences = manifest["timeline"].get("sentences") or []
    pool = DRP.portrait_pool(db, case.id, sentences, DRP.person_keys(db, case, plan_row), NS.load(db, case.id, language))
    usable = [p for p in pool if p.refused is None]
    if not usable:
        raise AwaitingPortrait(
            "Awaiting portrait choice: no photo is chosen for the pencil drawing, and no film is made without it. Open Review pictures "
            "and give at least one approved photo of a person a drawing priority.")
    gaps = (json.loads(plan_row.validation_json or "{}").get("plan") or {}).get("gaps") or []
    bad = DP.uncoverable(gaps, pool)
    if bad:
        raise AwaitingPortrait(DRP.no_portrait_message(language, bad, pool))
    plan = json.loads(plan_row.validation_json or "{}").get("plan") or {}
    shots = DP.estimated_shots(float(manifest.get("duration_seconds") or 0.0), gaps,
                               sum(v for k, v in (plan.get("alternatives") or {}).items() if k != "map") + (plan.get("alternatives") or {}).get("map", 0.0))
    drawing = DP.plan_drawing(shots, pool)
    record = {"needed": len(drawing.portraits), "speed": round(drawing.speed, 3),
              "pool": [DRP.record_of(p) for p in pool],
              "estimate": {"duration": float(manifest.get("duration_seconds") or 0.0), "gaps": gaps,
                           "card_seconds": sum((plan.get("alternatives") or {}).values())},
              "order": [{"code": p["code"], "started": p["started"], "finished": p["finished"]} for p in drawing.portraits],
              "uncovered": drawing.uncovered}
    validation = json.loads(plan_row.validation_json or "{}")
    validation.setdefault("mvp", {})["portraits"] = record
    plan_row.validation_json = json.dumps(validation, ensure_ascii=False)
    db.commit()
    return {"portraits": len(pool), "usable": len(usable), "gaps_checked": len(gaps), "needed": record["needed"],
            "speed": record["speed"]}


async def stage_portraits_ready(db: Session, case: Case, plan_row: VisualPlan, manifest: dict, language: str, wait: bool) -> dict:
    """The portraits stage of a run. A planning run only checks that every gap can have a portrait. A film run also makes sure the portraits
    the film needs are made and that they are enough: it orders what is missing (the planner's check orders the next photo when what is
    made does not cover the film), waits for the portraits to be made, and checks again. Only a portrait still missing after
    `drawing.creation_wait_seconds`, or every chosen photo made and still not enough, stops the run, with a message for the owner."""
    import asyncio
    import time

    from app.documentary.drawing import service as S
    from app.documentary.drawing.script import awaiting_creation, not_made
    from app.documentary.pipeline.errors import AwaitingPortrait

    result = stage_portraits(db, case, plan_row, manifest, language)
    if not wait:
        return result
    cfg = ai_config.drawing_settings()
    deadline = time.monotonic() + cfg.creation_wait_seconds
    while True:
        db.expire_all()
        record = json.loads(plan_row.validation_json or "{}")["mvp"]["portraits"]
        missing = not_made(db, case.id, [o["code"] for o in record["order"]])
        if missing:
            ordered = S.order(db, case.id, missing)
            if time.monotonic() >= deadline:
                raise awaiting_creation(missing, record["needed"], ordered)
        else:
            check = S.check(db, case.id)
            if check.get("enough") or not check.get("checked"):
                return {**result, "made": check.get("made"), "waited": True}
            if check.get("exhausted"):
                raise AwaitingPortrait("Awaiting portrait choice: every photo you chose is made and their drawing time is still not enough for the "
                                       "film. Open Review pictures and give more approved photos of people a drawing priority.")
            if time.monotonic() >= deadline:
                raise awaiting_creation(check.get("ordered") or ["the next photo"], record["needed"], check.get("ordered"))
        await asyncio.sleep(cfg.poll_seconds)


def stage_complete(plan_row: VisualPlan, language: str) -> dict:
    """The end of planning: every moment has a picture, a video or a graphic, or what is still bare is reported. The owner has
    reviewed twice by now and the planner has covered what it could (a gap under eight seconds from the neighbouring pictures,
    a longer one by the drawing), so a bare moment is reported, never asked about again."""
    plan = json.loads(plan_row.validation_json or "{}").get("plan") or {}
    gaps = plan.get("gaps") or []
    if not gaps:
        return {"gaps": 0, "alternatives": plan.get("alternatives", {})}
    seconds = round(sum(g["end"] - g["start"] for g in gaps), 1)
    beats = sorted({g["beat"] for g in gaps})
    shown = f"{', '.join(beats[:12])}{'...' if len(beats) > 12 else ''}"
    return {"gaps": len(gaps), "bare_seconds": seconds, "alternatives": plan.get("alternatives", {}),
            "degraded": f"{len(gaps)} moment(s) ({seconds}s) of the {language} film are still bare, in beats {shown}"}


def music_in_film(script: dict) -> int:
    """The music placements of the film's story: the closing track of the ending is no placement of the audio plan."""
    return sum(1 for cue in script.get("music") or [] if cue.get("role") != "outro")


def stage_coverage(db: Session, needs_plan: VisualPlan, script: dict, manifest: dict) -> dict:
    report = CV.measure(script, needs_plan, db, manifest["timeline"].get("sentences") or [])
    verdict = CV.verdict(report)
    planned_music = len((manifest.get("mix") or {}).get("placements") or [])
    music = {"planned": planned_music, "in_film": music_in_film(script)}
    host = {"required": host_required(), "avatar_in_film": bool(script.get("avatar_used")),
            "seconds": round(sum(h.get("seconds", 0.0) for h in (script.get("host") or [])
                                 if isinstance(h, dict)), 1)}
    overridden = sorted({sh["asset_id"] for sh in script.get("shots") or [] if sh.get("asset_id")} & {
        a.asset_code for a in db.query(VisualAsset).filter(
            VisualAsset.case_id == needs_plan.case_id,
            VisualAsset.rights_reason.like(f"{VF.OVERRIDE_PREFIX}%")).all()})
    if overridden:
        verdict["publication_blockers"].append(
            f"{len(overridden)} picture(s) are used on the owner's rights decision and need a licence before publication")
    if host["required"] and not host["avatar_in_film"]:
        verdict["blocking"].append("the film carries no host avatar (the host is required)")
    if music["planned"] != music["in_film"]:
        verdict["blocking"].append(f"{music['planned']} music placement(s) planned, {music['in_film']} in the film")
    verdict["blocking"] += PF.problems(script.get("shots") or [], script.get("duration"), script.get("host"))      # what the planner's repair left (nothing, when it did its work)
    verdict["review_ready"] = not verdict["blocking"]
    return {**report, **verdict, "host": host, "music": music}


def stage_review(db: Session, case: Case, language: str, production_script_id: int, render_path: Path,
                 coverage: dict, file_probe: dict) -> dict:
    """Record the rendered file and move to owner review only if every technical check passed."""
    cfg = ai_config.mvp().coverage
    problems = list(coverage.get("blocking") or [])
    black = file_probe["black_seconds"] - float(coverage.get("opening_gap_seconds") or 0.0)          # the opening block's dark gap is meant
    if black > cfg.max_black_frame_seconds * 4:
        problems.append(f"{round(black, 2)}s of black frames in the file")
    if file_probe["frozen_stretches"]:
        problems.append(f"{len(file_probe['frozen_stretches'])} frozen stretch(es) in the file")
    if not file_probe.get("audio_codec"):
        problems.append("the file has no audio stream")
    validation = {"review_ready": not problems, "blocking": problems, "coverage": coverage,
                  "file": file_probe, "publication_blockers": coverage.get("publication_blockers", [])}
    review = RV.open_review(db, case.id, language)
    if review.state == "IMPLEMENTING":
        RV.advance(db, review, "PRODUCING")
    if review.state == "PRODUCING":
        RV.advance(db, review, "VALIDATING")
    RV.submit_for_review(db, review, production_script_id=production_script_id, render_path=render_path,
                         validation=validation)
    if review.state == "AWAITING_OWNER_REVIEW" and language not in ai_config.mvp().review.owner_review_languages:
        RV.decide(db, review, "APPROVED", "Approved without owner review: the checks passed and this language is not in "
                  "review.owner_review_languages.", review.render_sha256)
    return {"review_id": review.id, "state": review.state, "review_ready": validation["review_ready"],
            "blocking": problems, "render_sha256": review.render_sha256}
