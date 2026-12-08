"""The visual plan of a stretch of a film, built from what the existing planners already hold (blueprint, needs plan, approved/verified assets with their
rights, detective-board cards, reveal-aware facts). Read-only on the case; nothing is generated here."""

from __future__ import annotations

import json
import re

from sqlalchemy.orm import Session

from app.db.models import (
    BoardPlan,
    Case,
    EditorialBlueprint,
    MvpCandidate,
    MvpRequirement,
    VisualAsset,
    VisualPlan,
)
from app.documentary.mvp.needs import build_pack, fold, latest_mvp_plan
from app.documentary.visual_selection import rights_gate
from app.documentary.visual_selection.continuity import Registry
from app.documentary.visual_selection.cost import per_image_eur
from app.documentary.visual_selection.decision import decide, is_sensitive
from app.documentary.visual_selection.inspector import inspect_plan
from app.documentary.visual_selection.model import AssetView, Segment, VisualDecision
from app.documentary.visual_selection.scene import region_of
from app.documentary.visual_selection.settings import settings

YEAR = re.compile(r"\b(1[89]\d\d|20\d\d)\b")


def package_approval(db: Session, case_id: int) -> str | None:
    """The time of the owner's recorded approval of the case's picture package, else None (read-only). The approval stays with the case when the package changes later
    (visual_gate), so only that it was given counts here."""
    from app.documentary.mvp import visual_gate

    state = visual_gate.status(db, case_id)
    return state["approved_at"] if state.get("state") == "approved" else None


def asset_views(db: Session, plan: VisualPlan) -> list[AssetView]:
    approved_at = package_approval(db, plan.case_id)
    beats: dict[int, tuple[str | None, set[str]]] = {}
    for cand, req in (db.query(MvpCandidate, MvpRequirement).join(MvpRequirement, MvpRequirement.id == MvpCandidate.requirement_id)
                      .filter(MvpRequirement.visual_plan_id == plan.id, MvpCandidate.final_status == "approved").order_by(MvpCandidate.id).all()):
        entity, seen = beats.setdefault(cand.visual_asset_id, (req.entity_key, set()))
        seen.add(req.beat_id)
    out: list[AssetView] = []
    for a in db.query(VisualAsset).filter(VisualAsset.case_id == plan.case_id, VisualAsset.id.in_(list(beats) or [0])).all():
        rec = rights_gate.rights_record(a)
        entity, seen = beats[a.id]
        own = rights_gate.usable(a)
        usable = rights_gate.usable_with_package(a, approved_at is not None)
        approval = "recorded editorial approval" if a.editorial_approved_at else (f"owner approval of the picture package, {approved_at}" if usable and not own else (f"cleared rights status {a.rights_status}" if usable else "none"))
        out.append(AssetView(code=a.asset_code, kind=a.asset_type if a.asset_type in ("photo", "video") else "photo", subject=a.subject_type, title=a.title or "",
                             entity=entity, verified=a.verification_status == "verified", usable=usable, rights_status=a.rights_status,
                             rights_note=f"{rec['licence']}; commercial: {rec['commercial_rights']}; {approval}", beats=sorted(seen), draw_priority=a.draw_priority,
                             source=a.source_name or a.source_url or "", licence=a.license or "unknown (web image search result)", approval=approval))
    return out


def board_layers(db: Session, case_id: int, language: str = "en") -> dict[str, list[str]]:
    rows = db.query(BoardPlan).filter(BoardPlan.case_id == case_id).order_by(BoardPlan.id.desc()).all()
    row = next((r for r in rows if language in json.loads(r.languages_json or "[]")), None)
    out: dict[str, list[str]] = {}
    for c in (json.loads(row.plan_json).get("cards") or []) if row else []:
        out.setdefault(c["beat_id"], []).append(f"detective_board card '{(c.get('title') or {}).get(language, '')}' ({c['kind']})")
    return out


def _details(pack: dict, beat: dict, setting: str | None) -> list[str]:
    """Verified details for a reconstruction: the claims of the beat's own facts that name the setting, minus anything graphic."""
    if not setting:
        return []
    wanted = {w for w in fold(setting).split() if len(w) > 3}
    facts = {f["id"]: f for f in pack["facts"]}
    found: list[str] = []
    for fid in list(beat.get("reveals") or []) + list(beat.get("relies_on") or []):
        f = facts.get(fid)
        text = f["claim"] if f else ""
        if f and wanted & set(fold(text).split()) and not any(t in text.lower() for t in settings()["sensitive_terms"]):
            found.append(text[:160])
    return found[:5]


def build_segments(db: Session, case: Case, blueprint: EditorialBlueprint, plan: VisualPlan, first: str, seconds_limit: float, speakers: dict[str, str] | None = None) -> list[Segment]:
    bp = json.loads(blueprint.blueprint_json)
    req = json.loads(plan.requirements_json)
    entities = {e["key"]: e for e in req["entities"]}
    per_beat = {b["beat_id"]: b for b in req["beats"]}
    pack, _ = build_pack(db, case.id)
    assets = asset_views(db, plan)
    layers = board_layers(db, case.id)
    segments: list[Segment] = []
    total = 0.0
    started = False
    for b in bp["beats"]:
        started = started or b["id"] == first
        if not started:
            continue
        seconds = b.get("words", 0) / settings()["words_per_second"]
        if segments and total + seconds > seconds_limit:
            break
        total += seconds
        need = per_beat.get(b["id"]) or {}
        ents = [{"key": r["entity"], "type": entities[r["entity"]]["type"], "name": entities[r["entity"]]["name"], "role_needed": r["role_needed"], "need": r["need"]}
                for r in need.get("requirements") or []]
        place = next((e for e in ents if e["type"] in ("place", "building")), None)
        setting = place["name"] if place else None
        if setting is None and b.get("visual_intent") in settings()["place_intents"]:
            setting = case.location
        date = need.get("date_text")
        year = YEAR.search(date or "")
        extra = list(layers.get(b["id"], []))
        if date:
            extra.append(f"date overlay '{date}'")
        if need.get("map_place"):
            extra.append(f"zoom map '{need['map_place']}'")
        if b.get("visual_intent") == "person":
            extra.append("portrait drawing window (film-level layer)")
        segments.append(Segment(
            segment_id=b["id"], scene_id=b.get("act_id") or "full", speaker=(speakers or {}).get(b["id"], "narrator"), purpose=b.get("purpose") or "", summary=b.get("summary") or "",
            visual_intent=b.get("visual_intent") or "hold_current", attention=b.get("attention") or "", human_focus=b.get("human_focus"), seconds=round(seconds, 1), entities=ents,
            existing_layers=extra, map_place=need.get("map_place"), date_text=date, people_names=[e["name"] for e in req["entities"] if e["type"] == "person"], region=region_of(case.location), period=f"set in {year.group(1)}" if year else None, setting=setting,
            verified_details=_details(pack, b, setting), unknown_details=(["exact appearance of the place on the day (weather, light, vegetation)", "exact layout of the area at the time"] if setting else []),
            assets=assets))
    return segments


def build_plan(db: Session, case: Case, blueprint_id: int, first: str, seconds_limit: float = 300.0) -> dict:
    blueprint = db.get(EditorialBlueprint, blueprint_id)
    plan = latest_mvp_plan(db, blueprint_id)
    segments = build_segments(db, case, blueprint, plan, first, seconds_limit)
    cost, source = per_image_eur(db, case.id)
    registry = Registry.load(db, case.id)
    decisions: list[VisualDecision] = []
    used: set[str] = set()
    for i, seg in enumerate(segments):
        d = decide(seg, registry, decisions[-1] if decisions else None, cost, i, used)
        used.update(a["id"] for a in d.authentic_assets)
        key = d.continuity_requirements.get("key")
        if d.reconstruction_status == "needs_generation" and key and d.generation_requirements:
            registry.add(key, {"asset_code": f"planned:{seg.segment_id}", "category": d.selected_category, "anchor": d.generation_requirements["anchor"]})
        decisions.append(d)
    dicts = [d.as_dict() for d in decisions]
    people = segments[0].people_names if segments else []
    return {"case_id": case.id, "blueprint_id": blueprint_id, "needs_plan_id": plan.id, "first_segment": first, "package_approved_at": package_approval(db, case.id), "seconds": round(sum(s.seconds for s in segments), 1),
            "per_image_eur": cost, "per_image_eur_source": source, "segments": [{"segment": s.__dict__ | {"assets": [a.code for a in s.assets if a.entity in {e["key"] for e in s.entities}]}, "decision": d} for s, d in zip(segments, dicts, strict=True)],
            "inspection": inspect_plan(dicts, people, {s.segment_id: s.seconds for s in segments}), "sensitive_segments": [s.segment_id for s in segments if is_sensitive(s)]}
