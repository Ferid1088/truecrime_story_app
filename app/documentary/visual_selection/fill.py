"""Gap filling for the production flow. The Main Visual Planner directs the film; the stretches that no existing source (approved pictures, clips, topical matches)
can fill are the planner's `gaps`. Before the planner falls back to repeating neighbouring pictures, this fills them with generated situation and environment pictures
(evidence-based, illustrative or symbolic, never a person): decided by `decision.decide_fill`, generated through the existing image path, registered as ordinary
library assets and offered to the existing director as approved candidates of the beat. Nothing the planner placed is removed."""

from __future__ import annotations

import asyncio
import json
import logging
import math

from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.core.concurrency import limit_size
from app.db.models import (
    Case,
    EditorialBlueprint,
    MvpRequirement,
    VisualAsset,
    VisualPlan,
)
from app.documentary import storage
from app.documentary.mvp.needs import build_pack, fold
from app.documentary.visual_selection import reconstruct as RC
from app.documentary.visual_selection import scene as SC
from app.documentary.visual_selection.continuity import Registry, continuity_key
from app.documentary.visual_selection.cost import per_image_eur
from app.documentary.visual_selection.decision import decide_fill
from app.documentary.visual_selection.model import Segment
from app.documentary.visual_selection.plan import _details
from app.documentary.visual_selection.settings import settings
from app.documentary.visuals.usage import GENERIC, limit_of
from app.services.budget import BudgetStopped

log = logging.getLogger(__name__)


def images_needed(gaps: list[dict]) -> dict[str, int]:
    """Pictures per beat: one for every `motion.max_map_seconds` of bare time (a generated picture is a stand-in, held no longer than that), at most
    `fill.max_images_per_beat`."""
    cfg = settings()["fill"]
    still = ai_config.motion.max_map_seconds
    out: dict[str, int] = {}
    for g in gaps:
        seconds = g["end"] - g["start"]
        if seconds >= cfg["min_gap_seconds"]:
            out[g["beat"]] = out.get(g["beat"], 0) + max(1, math.ceil(seconds / still))
    return {b: min(n, cfg["max_images_per_beat"]) for b, n in out.items()}


def _place_in_words(said: str, entities: list[dict]) -> dict | None:
    words = {w for w in fold(said).split() if len(w) > 2}
    for e in entities:
        if e["type"] in ("place", "building") and {w for w in fold(e["name"]).split() if len(w) > 2} <= words:
            return e
    return None


def segment_for(beat: dict, said: str, req: dict, pack: dict, case: Case, variant: int) -> Segment:
    """One situation segment for a bare stretch of a beat: its place from the beat's own needs, else a place the spoken words name, else a kind of place they name,
    else none (a symbolic picture). The spoken words feed the sensitivity check only; no sentence reaches the prompt."""
    entities = {e["key"]: e for e in req["entities"]}
    own = next((entities[r["entity"]] for r in (req["beats_by_id"].get(beat["id"]) or {}).get("requirements", []) if r["entity"] in entities
                and entities[r["entity"]]["type"] in ("place", "building")), None)
    place = own or _place_in_words(said, req["entities"])
    kind = None if place else SC.mentions_place(said)
    setting = place["name"] if place else kind
    return Segment(
        segment_id=beat["id"], scene_id=beat.get("act_id") or "full", speaker="narrator", purpose=beat.get("purpose") or "", summary=f"{beat.get('summary') or ''} {said}",
        visual_intent="atmosphere", attention=beat.get("attention") or "", human_focus=None, seconds=0.0, entities=[], people_names=[e["name"] for e in req["entities"] if e["type"] == "person"],
        region=SC.region_of(case.location), setting=setting, verified_details=_details(pack, beat, setting) if place else [], variant=variant,
        unknown_details=["exact appearance of the place on the day"] if setting else [])


def _attached(db: Session, plan: VisualPlan) -> dict[str, list[str]]:
    """beat -> codes of the generated pictures this layer already offered to the plan (a second run reuses them instead of paying again)."""
    out: dict[str, list[str]] = {}
    for req in db.query(MvpRequirement).filter(MvpRequirement.visual_plan_id == plan.id, MvpRequirement.requirement_key.like("%.vs%")):
        spec = json.loads(req.spec_json or "{}")
        if spec.get("source") == "visual_selection":
            out.setdefault(req.beat_id, []).append(spec["asset"])
    return out


async def _make(bind, case_id: int, req: dict, names: list[str], decision: dict, slot: asyncio.Semaphore, provider=None) -> tuple[int, float] | Exception:
    """One image in its own session (the images are made two at a time); returns (asset id, ledger EUR) or the error."""
    async with slot:
        with Session(bind) as db:
            try:
                case = db.get(Case, case_id)
                record, text = await RC.generate(db, case, req, names, storage.case_dir(case_id) / "visual_selection", decision["segment_id"], provider)
                asset = RC.register_asset(db, case, record, req, decision, text)
                return asset.id, float(record.cost_eur or 0.0)
            except Exception as e:           # noqa: BLE001 - reported per picture; a budget stop is raised by the caller after the finished pictures are attached
                return e


def plan_jobs(db: Session, case: Case, needs_plan: VisualPlan, bp_row: EditorialBlueprint, gaps: list[dict]) -> dict:
    """What the bare stretches need, decided and not yet paid: per picture the beat, the continuity key and either an existing generated picture to reuse or the
    generation requirement and decision of a new one. Read-only on the database."""
    blueprint = json.loads(bp_row.blueprint_json or "{}")
    beats = {b["id"]: b for b in blueprint.get("beats") or []}
    needs = json.loads(needs_plan.requirements_json or "{}")
    needs["beats_by_id"] = {b["beat_id"]: b for b in needs.get("beats") or []}
    pack, _ = build_pack(db, case.id)
    registry, attached = Registry.load(db, case.id), _attached(db, needs_plan)
    cost, cost_source = per_image_eur(db, case.id)
    wanted, said_by_beat = images_needed(gaps), {}
    for g in gaps:
        said_by_beat.setdefault(g["beat"], []).append(g.get("said") or "")
    plan_use: dict[str, int] = {}
    for codes in attached.values():
        for c in codes:
            plan_use[c] = plan_use.get(c, 0) + 1
    jobs, report_beats = [], {}
    for beat_id, n in wanted.items():
        beat = beats.get(beat_id)
        if beat is None:
            continue
        have = list(attached.get(beat_id, []))
        said = " ".join(said_by_beat[beat_id])
        report_beats[beat_id] = {"wanted": n, "already": len(have)}
        for variant in range(max(n - len(have), 0)):
            segment = segment_for(beat, said, needs, pack, case, 0)
            key = continuity_key("place", segment.setting) if segment.setting else continuity_key("symbol", "situation")
            segment.variant = len([e for e in registry.entries.get(key, [])])          # the next picture of this place: its next kind of view
            decision = decide_fill(segment, registry, cost)
            spare = None
            if segment.variant >= SC.capacity(segment.setting):          # every view of this place exists already: an existing one is shown again, within the repetition limit
                spare = next((e for e in registry.entries.get(key, []) if not e["asset_code"].startswith("planned:") and e["asset_code"] not in have
                              and plan_use.get(e["asset_code"], 0) < limit_of(GENERIC)), None)
                if spare is None:
                    continue
            if spare:
                have.append(spare["asset_code"])
                plan_use[spare["asset_code"]] = plan_use.get(spare["asset_code"], 0) + 1
                jobs.append((beat_id, key, None, spare["asset_code"]))
                continue
            req = dict(decision.generation_requirements, continuity_key=key)
            jobs.append((beat_id, key, (req, decision.as_dict()), None))
            registry.add(key, {"asset_code": f"planned:{beat_id}:{variant}", "category": decision.selected_category, "anchor": req["anchor"]})
    return {"jobs": jobs, "beats": report_beats, "names": [e["name"] for e in needs["entities"] if e["type"] == "person"], "per_image": cost, "per_image_source": cost_source}


async def _round(db: Session, case: Case, needs_plan: VisualPlan, bp_row: EditorialBlueprint, gaps: list[dict], provider) -> dict:
    decided = plan_jobs(db, case, needs_plan, bp_row, gaps)
    jobs, report_beats, names, cost, cost_source = decided["jobs"], decided["beats"], decided["names"], decided["per_image"], decided["per_image_source"]
    registry = Registry.load(db, case.id)
    slot = asyncio.Semaphore(limit_size("image"))
    reused = sum(1 for j in jobs if j[2] is None)
    generated = await asyncio.gather(*(_make(db.get_bind(), case.id, j[2][0], names, j[2][1], slot, provider) for j in jobs if j[2]))
    results = iter(generated)
    spent, failures, made, budget_stop = 0.0, [], 0, None
    for beat_id, key, new, code in jobs:
        if new is None:
            asset = db.query(VisualAsset).filter_by(case_id=case.id, asset_code=code).one()
        else:
            outcome = next(results)
            if isinstance(outcome, Exception):
                if isinstance(outcome, BudgetStopped):
                    budget_stop = outcome
                failures.append({"beat": beat_id, "error": f"{type(outcome).__name__}: {outcome}"[:300]})
                continue
            asset = db.get(VisualAsset, outcome[0])
            spent += outcome[1]
            made += 1
            registry.add(key, {"asset_code": asset.asset_code, "category": new[1]["selected_category"], "anchor": new[0]["anchor"]})
        RC.attach_to_plan(db, needs_plan, beat_id, asset, key)
        report_beats[beat_id]["attached"] = report_beats[beat_id].get("attached", 0) + 1
    report = {"beats": report_beats, "generated": made, "reused": reused, "ledger_eur": round(spent, 4), "per_image_estimate_eur": cost, "estimate_source": cost_source,
              "estimated_eur": round(cost * sum(1 for j in jobs if j[2]), 4), "failures": failures}
    report["budget_stop"] = budget_stop
    return report


async def fill_gaps(db: Session, case: Case, needs_plan: VisualPlan, bp_row: EditorialBlueprint, gaps: list[dict], provider=None) -> dict:
    """Generate and attach the pictures the planner's bare stretches need. A second round hands out what the first made to the stretches that had no new view left
    (an existing picture is shown again within the repetition limit). Returns the report: what was reused and generated, the ledger cost, the stretches that still
    have no picture, and the failures (a failed picture leaves its stretch to the planner's own fallback, and is reported)."""
    if not settings()["fill"]["enabled"]:
        return {"enabled": False}
    total = {"generated": 0, "reused": 0, "ledger_eur": 0.0, "failures": [], "beats": {}}
    stop = None
    for _ in range(2):
        round_ = await _round(db, case, needs_plan, bp_row, gaps, provider)
        for k in ("generated", "reused", "ledger_eur"):
            total[k] += round_[k]
        total["failures"] += round_["failures"]
        total["beats"] = round_["beats"]
        total["per_image_estimate_eur"], total["estimate_source"] = round_["per_image_estimate_eur"], round_["estimate_source"]
        stop = round_["budget_stop"]
        if stop is not None or not round_["generated"] and not round_["reused"]:
            break
    total["ledger_eur"] = round(total["ledger_eur"], 4)
    total["unfilled_pictures"] = sum(max(v["wanted"] - v["already"] - v.get("attached", 0), 0) for v in total["beats"].values())
    log.info("case %s: visual-selection gap fill: %s", case.id, {k: v for k, v in total.items() if k != "beats"})
    if stop is not None:
        raise stop
    return total

