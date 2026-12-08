"""The per-segment decision. It extends the existing visual intelligence: the blueprint's `visual_intent`, the planner's requirements, the verified
and rights-checked assets, and the techniques the existing planners already give a segment (cards, boards, maps, documents, portraits) are all inputs.
A technique the existing planners provide is kept unchanged; reconstructions are only one more option, used where nothing authentic and usable and
no existing technique carries the narrative. Deterministic: the same inputs give the same decision."""

from __future__ import annotations

from app.documentary.visual_selection import labels as LB
from app.documentary.visual_selection import scene as SC
from app.documentary.visual_selection.continuity import Registry, continuity_key, new_anchor
from app.documentary.visual_selection.cost import motion_for
from app.documentary.visual_selection.model import AssetView, Segment, VisualDecision
from app.documentary.visual_selection.settings import settings

CATEGORY_NAME = {k: v["name"] for k, v in settings()["categories"].items()}


def is_sensitive(segment: Segment) -> bool:
    text = f"{segment.summary} {' '.join(segment.verified_details)}".lower()
    return any(t in text for t in settings()["sensitive_terms"])


def _matches(asset: AssetView, segment: Segment) -> bool:
    names = {e["key"] for e in segment.entities}
    focus = (segment.human_focus or "").lower()
    return bool(segment.segment_id in asset.beats or (asset.entity and asset.entity in names) or (focus and asset.subject == "person" and focus in asset.title.lower()))


def _unfit(asset: AssetView, segment: Segment) -> bool:
    """A picture is left out of category A when its caption marks it as a stock-library image (rights cannot be established) or, for a person picture, names another
    person of the case than the segment's focus (a suspect's photo is never the victim's introduction)."""
    low = asset.title.lower()
    if any(m in low for m in settings()["stock_markers"]):
        return True
    focus = (segment.human_focus or "").lower()
    if asset.subject == "person" and any(t in low for t in settings()["graphic_caption_terms"]):
        return True                                      # a portrait whose caption is about the injury is not the calm picture of the person
    if asset.subject == "person" and focus:
        others = [n.lower() for n in segment.people_names if n.lower() != focus]
        return any(n in low for n in others) and focus not in low
    return False


def _authentic(segment: Segment, wanted: set[str], used: set[str] | None = None) -> tuple[AssetView | None, AssetView | None]:
    """(the best usable verified authentic asset of the wanted subjects that fits the segment, a fitting one whose rights are not established). Best: approved for
    this very beat, then the owner's photo priority, then a picture not shown earlier in the plan."""
    fitting = [a for a in segment.assets if a.kind != "generated" and (a.subject in wanted) and _matches(a, segment) and not _unfit(a, segment)]
    rank = lambda a: (segment.segment_id not in a.beats, a.code in (used or set()), a.draw_priority if a.draw_priority is not None else 99)  # noqa: E731
    usable = next(iter(sorted((a for a in fitting if a.usable and a.verified), key=rank)), None)
    blocked = next((a for a in fitting if not a.usable), None)
    return usable, blocked


def _technique(segment: Segment) -> str | None:
    """The existing technique that already carries this segment, if any: stated by the existing planners, else implied by the blueprint's intent
    together with the data the planner holds for it (a place for a map, a date for a timeline card)."""
    cfg = settings()
    if segment.existing_technique:
        return segment.existing_technique
    intent = segment.visual_intent
    tech = cfg["intent_to_technique"].get(intent)
    if intent == "map" and segment.map_place:
        return tech
    if intent == "timeline_date" and segment.date_text:
        return tech
    if intent in ("document", "typography", "evidence_object") and any(e.get("type") == "document" for e in segment.entities):
        return tech
    return None


def _eligible(segment: Segment, authentic_ok: bool, technique: str | None) -> list[str]:
    cfg = settings()
    out: list[str] = []
    if authentic_ok:
        out.append("A")
    if technique:
        out.append("E")
    place_like = segment.visual_intent in cfg["place_intents"] or bool(segment.setting)
    if segment.setting and len(segment.verified_details) >= cfg["inspector"]["min_verified_details_for_B"] and SC.documented(segment) and segment.visual_intent not in cfg["person_intents"]:
        out.append("B")
    if place_like and segment.visual_intent not in cfg["person_intents"]:
        out.append("C")
    out.append("D")
    return out


def _order(speaker: str, eligible: list[str]) -> list[str]:
    prefs = settings()["speaker_preferences"].get(speaker) or settings()["speaker_preferences"]["narrator"]
    return sorted(eligible, key=lambda c: prefs.index(c) if c in prefs else len(prefs))


def _describe(category: str, segment: Segment, technique: str | None, asset: AssetView | None) -> str:
    if category == "A" and asset:
        return f"Authentic {asset.subject or 'material'}: {asset.title[:120]}"
    if category == "E":
        return f"Existing investigative technique ({technique}) carries the segment"
    if category == "B":
        return f"Evidence-based reconstruction of {segment.setting}, only the documented details: {'; '.join(segment.verified_details[:3])}"
    if category == "C":
        return f"Illustrative, representative view of {segment.setting or 'the area'} for the period; not the real place or event"
    if category == "D":
        return "Symbolic, indirect image (empty room, quiet street, light through a window); no person, no event shown"
    return "Keep the current visual"


def _cost(category: str, reusing: bool, per_image: float) -> float:
    return 0.0 if reusing or category not in ("B", "C", "D") else per_image


def decide(segment: Segment, registry: Registry, previous: VisualDecision | None, per_image_eur: float, index: int = 0, used: set[str] | None = None) -> VisualDecision:
    cfg = settings()
    sensitive = is_sensitive(segment)
    technique = _technique(segment)
    wanted = {"person"} if segment.visual_intent in cfg["person_intents"] else {"place", "building", "object", "document", "memorial", "footage", "cctv"}
    usable, blocked = _authentic(segment, wanted, used)
    warnings: list[str] = []
    if blocked:
        warnings.append(f"authentic asset {blocked.code} fits but its rights are not established ({blocked.rights_status}): next category used")
    availability = "available" if usable else ("unusable_rights" if blocked else "none")

    key = continuity_key("place", segment.setting) if segment.setting else (continuity_key("person", segment.human_focus) if segment.human_focus else None)
    reusable = registry.lookup(key) if key else None
    asset_code = usable.code if usable else (reusable["asset_code"] if reusable else None)

    # 1. keep the current visual: a holding segment, or only the speaker changed over the same place and intent
    speaker_only = (previous is not None and previous.selected_category in ("A", "B", "C", "D") and previous.continuity_requirements.get("key") == key
                    and key is not None and previous.speaker_id != segment.speaker and previous.narrative_purpose == segment.purpose)
    holding = segment.visual_intent in cfg["holding_intents"] or (segment.purpose in cfg["holding_purposes"] and technique is None)
    if previous is not None and (holding or speaker_only):
        why = "a speaker change alone does not change the visual" if speaker_only and not holding else "the blueprint holds the current visual; a change would add nothing"
        return _kept(previous, _build("K", segment, None, None, why, sensitive, key, None, availability, usable, blocked, warnings, previous.existing_reusable_asset, 0.0, "keep_current_visual", index))

    # 2. existing technique that carries the segment: kept unchanged, optionally combined
    order = _order(segment.speaker, _eligible(segment, usable is not None, technique))
    category = order[0]
    if technique and (segment.visual_intent in cfg["graphic_intents"] or segment.existing_technique):
        category = "E"
    if segment.visual_intent in cfg["person_intents"] and usable is None:
        # never an invented recognisable face: a person without a usable photo is shown by the investigative card of the existing planners, else indirectly
        category = "E" if segment.existing_technique else "D"
        if category == "D":
            warnings.append("no usable authentic photo of the person: shown indirectly, no recognisable face is generated")
    if category in ("B", "C", "D") and segment.seconds < cfg["reconstruction_min_seconds"] and previous is not None:
        return _kept(previous, _build("K", segment, None, None, f"only {segment.seconds:.0f}s: a new image would not materially improve the film", sensitive, key, None, availability, usable, blocked, warnings, previous.existing_reusable_asset, 0.0, "keep_current_visual", index))

    reusing = reusable is not None and category in ("B", "C", "D")
    step = "reuse_existing_asset" if (reusing or (category == "A" and usable)) else ("graphic_instead_of_image" if category == "E" else "still_with_motion" if category in ("B", "C", "D") else "n/a")
    cost = _cost(category, reusing, per_image_eur)
    why = _why(category, segment, technique, usable, blocked, order, reusing)
    decision = _build(category, segment, technique if category == "E" else None, usable, why, sensitive, key, reusable if reusing else None, availability, usable, blocked, warnings, asset_code if (reusing or usable) else None, cost, step, index)

    decision.existing_layers = list(segment.existing_layers)
    if category == "A" and usable:
        decision.authentic_assets = [_provenance(usable)]
    overlays, cards = _split_layers(segment.existing_layers)
    long_enough = segment.seconds >= cfg["combination_min_seconds"]
    if category in ("A", "B", "C", "D") and long_enough and (overlays or cards):
        # an overlay-type element (date label, portrait window) is drawn over the picture; a full-frame card (board, map) follows it as its own shot
        decision.combination = {"base": category, "mode": "overlay" if overlays and not cards else "base_then_card", "layers": overlays + cards,
                                "note": "the existing layers keep their timing, reveal and animation; the base gives them a setting"}
    elif category == "E" and technique in cfg["combinable_techniques"] and long_enough:
        portrait = _authentic(segment, {"person"}, used)[0] if segment.human_focus and segment.visual_intent in cfg["portrait_hold_intents"] else None
        base_asset = portrait or usable
        base = "A" if base_asset else next((c for c in order if c in ("B", "C")), None)
        if base:
            if base_asset:
                decision.authentic_assets = [_provenance(base_asset)]
                decision.source_references = [base_asset.code]
                decision.existing_reusable_asset, decision.cost_step, decision.estimated_generation_cost_eur = base_asset.code, "reuse_existing_asset", 0.0
            decision.combination = {"base": base, "base_asset": base_asset.code if base_asset else None, "mode": "lead_in", "layers": [technique, *cards], "overlay_layers": overlays,
                                    "note": "the base shows the place while the narration sets the scene; the existing card then follows unchanged with its own timing and reveal"}
            if base != "A" and reusable is not None:
                decision.existing_reusable_asset, decision.reconstruction_status, decision.cost_step = reusable["asset_code"], "reuse_existing", "reuse_existing_asset"
                decision.continuity_requirements["same_as"] = reusable["asset_code"]
            elif base != "A":
                decision.estimated_generation_cost_eur = _cost(base, False, per_image_eur)
                decision.generation_requirements = _generation(base, segment, key, registry, sensitive)
                decision.reconstruction_status, decision.cost_step = "needs_generation", "still_with_motion"
    return decision


def _provenance(a: AssetView) -> dict:
    return {"id": a.code, "source": a.source, "licence": a.licence, "rights_status": a.rights_status, "approval": a.approval, "subject": a.subject, "title": a.title[:100]}


def _split_layers(layers: list[str]) -> tuple[list[str], list[str]]:
    """(overlay-type layers drawn over a picture, full-frame cards that are shots of their own)."""
    prefixes = tuple(settings()["overlay_layer_prefixes"])
    return [x for x in layers if x.startswith(prefixes)], [x for x in layers if not x.startswith(prefixes)]


def _kept(previous: VisualDecision, kept: VisualDecision) -> VisualDecision:
    """Keeping the current visual keeps its class, label duty and rights: nothing new is shown."""
    kept.transparency_class, kept.required_disclosure = previous.transparency_class, previous.required_disclosure
    kept.copyright_status, kept.source_references = f"unchanged ({previous.copyright_status})", previous.source_references
    kept.visual_description = f"Keep the current visual ({previous.segment_id}: {previous.category_name})"
    return kept


def decide_fill(segment: Segment, registry: Registry, per_image_eur: float) -> VisualDecision:
    """The decision for a stretch of the film that has no picture at all: only a generated situation or environment image can fill it (A and E were tried by the
    existing planners already). Never a person: the segment's intent is an environment."""
    sensitive = is_sensitive(segment)
    eligible = [c for c in _eligible(segment, False, None) if c in ("B", "C", "D") and (c == "D" or segment.setting)]
    category = _order(segment.speaker, eligible)[0]
    key = continuity_key("place", segment.setting) if segment.setting else None
    why = _why(category, segment, None, None, None, [category], False) + "; the stretch has no picture from any existing source"
    return _build(category, segment, None, None, why, sensitive, key, None, "none", None, None, [], None, _cost(category, False, per_image_eur), "still_with_motion", segment.variant)


def _why(category: str, segment: Segment, technique: str | None, usable, blocked, order: list[str], reusing: bool) -> str:
    base = {
        "A": "authentic, verified material with established rights explains this best",
        "E": f"the segment is carried by an existing technique ({technique}); it informs and is kept unchanged",
        "B": "no usable authentic image, and the evidence names the place with enough verified detail for a faithful reconstruction",
        "C": "no usable authentic image and too few verified details: an illustrative view of the region and period, not claimed as the real place",
        "D": "no usable authentic image and no verified place: an indirect, symbolic image sets the mood without inventing facts",
    }[category]
    extra = []
    if blocked and not usable:
        extra.append(f"authentic asset {blocked.code} exists but cannot be used (rights {blocked.rights_status})")
    if reusing:
        extra.append("an existing generated asset of the same place is reused (continuity, no new cost)")
    extra.append(f"speaker '{segment.speaker}' order {''.join(order)}")
    return base + "; " + "; ".join(extra)


def _generation(category: str, segment: Segment, key: str | None, registry: Registry, sensitive: bool) -> dict:
    cfg = settings()
    people = segment.people_names
    brief = SC.brief(segment, category, people, segment.region)
    anchor = (registry.anchor(key) if key else None) or new_anchor(segment.period, brief["prompt_setting"], brief["conditions"])
    return {"category": category, "angle": brief["angle"], "setting": brief["prompt_setting"], "assumptions": brief["assumptions"], "period": segment.period, "continuity_key": key,
            "anchor": anchor, "no_people": True, "indirect_only": sensitive or category in cfg["indirect_only_categories"],
            "verified_details": segment.verified_details[:5], "unknown_details": segment.unknown_details[:5]}


def _build(category: str, segment: Segment, technique: str | None, asset: AssetView | None, why: str, sensitive: bool, key: str | None, reusable: dict | None,
           availability: str, usable, blocked, warnings: list[str], asset_code: str | None, cost: float, step: str, index: int) -> VisualDecision:
    kind = asset.kind if asset else "photo"
    klass = LB.transparency_class(category if category != "K" else "A", technique, kind) if category != "K" else "AUTHENTIC_CASE_IMAGE"
    generated = category in ("B", "C", "D")
    status = "not_applicable"
    gen = None
    if generated:
        status = "reuse_existing" if reusable else "needs_generation"
        gen = None if reusable else _generation(category, segment, key, Registry(), sensitive)
    rights = (asset.rights_status if asset else ("owned (generated by the app)" if generated else "n/a"))
    copyright_status = (f"{rights}: established ({asset.approval})" if asset else
                        ("generated by the app, no third-party material is reproduced" if generated else
                         "app-made graphic from case facts" if category == "E" else "n/a"))
    ref = [asset.code] if asset else ([blocked.code] if blocked else [])
    d = VisualDecision(
        segment_id=segment.segment_id, scene_id=segment.scene_id, speaker_id=segment.speaker, narrative_purpose=segment.purpose, selected_category=category,
        category_name=CATEGORY_NAME[category], transparency_class=klass, visual_description=_describe(category, segment, technique, asset), selection_rationale=why,
        authentic_availability=availability, source_references=ref, verified_details=segment.verified_details[:6], unknown_details=segment.unknown_details[:6],
        copyright_status=copyright_status, reconstruction_status=status, required_disclosure=LB.disclosure(klass), existing_reusable_asset=asset_code,
        generation_requirements=gen, animation_requirements=(motion_for(category, index) if generated else ("existing renderer behaviour" if category == "E" else "existing camera move")),
        continuity_requirements={"key": key, "anchor": (gen or {}).get("anchor"), "same_as": reusable["asset_code"] if reusable else None},
        estimated_generation_cost_eur=cost, existing_technique=technique, kept_unchanged=category in ("E", "K"), sensitive=sensitive, cost_step=step, warnings=warnings)
    return d
