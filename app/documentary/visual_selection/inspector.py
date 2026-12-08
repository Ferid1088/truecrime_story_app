"""Visual-selection inspection. Two deterministic passes feed the existing QC loop (`production/critics.py`): a plan pass over the decisions and a
film pass over the shots of a production script. Every issue names the segment or shot, a severity and an actionable fix. These checks only add to the
existing critics (rhythm, repetition, honesty, rights, reveal, ...): none of those is changed."""

from __future__ import annotations

import json

from app.documentary.visual_selection import labels as LB
from app.documentary.visual_selection.settings import settings

GENERATED = ("B", "C", "D")


def _issue(code: str, severity: str, segment: str, why: str, fix: str) -> dict:
    return {"check": f"vs_{code}", "severity": severity, "segment": segment, "why": why, "fix": fix}


def inspect_plan(decisions: list[dict], person_names: list[str] | None = None, seconds: dict[str, float] | None = None) -> list[dict]:
    """The plan pass. `decisions` are VisualDecision dicts in film order."""
    cfg = settings()["inspector"]
    names = [n.lower() for n in person_names or [] if n]
    out: list[dict] = []
    anchors: dict[str, dict] = {}
    run_asset = run_cat = 0
    prev_asset = prev_cat = None
    changes = [(d["segment_id"], (seconds or {}).get(d["segment_id"])) for d in decisions if d["selected_category"] != "K"]
    for d in decisions:
        sid, cat = d["segment_id"], d["selected_category"]
        if not d.get("selection_rationale") or not d.get("narrative_purpose"):
            out.append(_issue("irrelevant", "medium", sid, "the visual has no stated purpose or rationale", "state what the visual communicates or keep the current visual"))
        if cat == "B" and len(d.get("verified_details") or []) < cfg["min_verified_details_for_B"]:
            out.append(_issue("unsupported_factual", "high", sid, "an evidence-based reconstruction rests on too few verified details", "use an illustrative reconstruction (C) or a graphic"))
        if cat in GENERATED:
            req = d.get("generation_requirements") or {}
            desc = f"{d.get('visual_description', '')} {req.get('setting', '')}".lower()
            if any(n in desc for n in names) or (req and not req.get("no_people")):
                out.append(_issue("invented_face", "high", sid, "a generated visual could show or name a real person", "remove the person; show the place empty or the person indirectly"))
            if not d["required_disclosure"].get("ai_disclosure") or not d["required_disclosure"].get("label_key"):
                out.append(_issue("missing_disclosure", "high", sid, "a generated visual has no reconstruction or illustration label", "attach the label of its transparency class"))
            if d.get("sensitive") and not req.get("indirect_only", True):
                out.append(_issue("graphic", "high", sid, "a sensitive segment is not limited to indirect, non-graphic imagery", "set indirect_only"))
            if d.get("reconstruction_status") == "needs_generation" and (d.get("existing_reusable_asset") or d.get("authentic_availability") == "available"):
                out.append(_issue("needless_cost", "medium", sid, "a new image is planned although an existing asset serves the segment", "reuse the existing asset"))
            key = (d.get("continuity_requirements") or {}).get("key")
            anchor = (d.get("continuity_requirements") or {}).get("anchor")
            if key and anchor:
                if key in anchors and anchors[key] != anchor and not (d.get("continuity_requirements") or {}).get("documented_reason"):
                    out.append(_issue("inconsistent_environment", "medium", sid, f"the same place ({key}) is reconstructed with a different look", "reuse the first reconstruction or its style anchor"))
                anchors.setdefault(key, anchor)
        if cat == "A" and not d.get("source_references"):
            out.append(_issue("copyright", "high", sid, "authentic material is planned without a source reference and rights record", "name the asset and its rights, or choose another category"))
        if cat == "A" and "established" not in d.get("copyright_status", "") and "owned" not in d.get("copyright_status", ""):
            out.append(_issue("copyright", "high", sid, "authentic material without established usage rights", "next category in the hierarchy"))
        asset = d.get("existing_reusable_asset")
        run_asset = run_asset + 1 if asset and asset == prev_asset else 1
        run_cat = run_cat + 1 if cat == prev_cat and cat not in ("E", "K") else 1
        if run_asset > cfg["max_consecutive_same_asset"]:
            out.append(_issue("repetition", "medium", sid, f"asset {asset} repeats {run_asset} segments in a row", "keep the current visual without a new cut, or another visual"))
        if run_cat > cfg["max_consecutive_same_category"]:
            out.append(_issue("repetition", "low", sid, f"{run_cat} segments in a row use category {cat}", "vary the category where the story allows"))
        prev_asset, prev_cat = asset, cat
    for sid, secs in changes:
        if secs is not None and secs < cfg["min_seconds_between_visual_changes"]:
            out.append(_issue("needless_change", "low", sid, f"the visual changes after only {secs:.1f}s", "keep the current visual"))
    generated = [d for d in decisions if d["selected_category"] in GENERATED]
    if generated:
        generic = sum(1 for d in generated if d["selected_category"] in ("C", "D")) / len(generated)
        if generic > cfg["generic_share_warning"] and len(generated) >= 3:
            out.append(_issue("generic_reliance", "low", generated[0]["segment_id"], f"{generic:.0%} of the generated visuals are generic (C or D)", "look for authentic or evidence-based alternatives"))
    return out


def shot_issues(script: dict, assets: dict, minutes: str = "") -> list[dict]:
    """The film pass, in the shape of the existing critics' issues. A generated visual (asset spec `visual_selection`) must carry the label of its class while
    it is on screen; an asset the plan marked as a reconstruction may not appear in a shot that claims to be evidence."""
    labels = [(o["start"], o["end"]) for o in script.get("overlays") or [] if o["kind"] == "label"]
    out: list[dict] = []
    for s in script.get("shots") or []:
        a = assets.get(s.get("asset_id") or "")
        if a is None or a.provider != "generated":
            continue
        meta = (json.loads(a.spec_json or "{}")).get("visual_selection")
        if not meta or not settings()["transparency"].get(meta.get("transparency_class"), {}).get("label_key"):
            continue
        if not any(st <= s["start"] + 0.5 and en >= s["end"] - 0.5 for st, en in labels):
            out.append({"check": "vs_missing_disclosure", "severity": "high", "shot": s["index"], "why": f"{meta['transparency_class']} visual without its on-screen label", "fix": "add_label"})
        if s.get("role") == "evidence":
            out.append({"check": "vs_misleading", "severity": "high", "shot": s["index"], "why": "a generated reconstruction is used in an evidence role", "fix": "set_role_illustration"})
    return out


def film_ai_disclosure(script: dict, assets: dict) -> bool:
    """Whether any visual of the film is generated and so needs the AI disclosure (YouTube `containsSyntheticMedia`, the Shorts disclosure gate)."""
    classes = []
    for s in script.get("shots") or []:
        a = assets.get(s.get("asset_id") or "")
        meta = json.loads(a.spec_json or "{}").get("visual_selection") if a is not None and a.provider == "generated" else None
        if meta:
            classes.append(meta["transparency_class"])
    return LB.needs_ai_disclosure(classes)
