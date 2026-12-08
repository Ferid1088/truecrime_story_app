"""A plan as readable text (the pilot file) and the owner's evaluation table."""

from __future__ import annotations

TABLE = ("credibility", "relevance", "cinematic quality", "factual reliability", "continuity", "originality", "copyright safety", "transparency", "repetition", "needless generation", "cost")


def _clock(seconds: float) -> str:
    return f"{int(seconds // 60):02d}:{int(seconds % 60):02d}"


def render_text(plan: dict, title: str) -> str:
    lines = [title, "=" * len(title), "",
             f"Case {plan['case_id']}, blueprint {plan['blueprint_id']}, needs plan {plan['needs_plan_id']}; first segment {plan['first_segment']}, {plan['seconds']:.0f} s "
             f"({_clock(plan['seconds'])}); words turned into seconds at the configured narration pace (no audio exists yet).",
             f"Estimated cost of one new image: EUR {plan['per_image_eur']} ({plan['per_image_eur_source']}).", ""]
    clock = 0.0
    for item in plan["segments"]:
        s, d = item["segment"], item["decision"]
        lines += [f"[{_clock(clock)}] {s['segment_id']}  {s['purpose']} / intent {s['visual_intent']}  ({s['seconds']:.0f} s, speaker {d['speaker_id']})",
                  f"  Narrative: {s['summary']}",
                  f"  Category: {d['selected_category']} {d['category_name']}  |  class {d['transparency_class']}",
                  f"  Visual: {d['visual_description']}",
                  f"  Why: {d['selection_rationale']}",
                  f"  Authentic material: {d['authentic_availability']}  {', '.join(d['source_references']) or '-'}  |  copyright: {d['copyright_status']}",
                  *[f"  PHOTO USED: {a['id']} ({a['subject']}) source {a['source']}; licence {a['licence']}; rights {a['rights_status']}; approval: {a['approval']}" for a in d.get("authentic_assets") or []],
                  f"  Label: {d['required_disclosure']['labels'].get('en') or 'none'}  |  AI disclosure: {'yes' if d['required_disclosure']['ai_disclosure'] else 'no'}",
                  f"  Verified: {'; '.join(d['verified_details']) or '-'}",
                  f"  Unknown/assumed: {'; '.join(d['unknown_details'] + ((d['generation_requirements'] or {}).get('assumptions') or [])) or '-'}",
                  f"  Continuity: {d['continuity_requirements'].get('key') or '-'}; same as {d['continuity_requirements'].get('same_as') or '-'}",
                  f"  Reuse / cost: {d['cost_step']}; existing asset {d['existing_reusable_asset'] or '-'}; new image EUR {d['estimated_generation_cost_eur']}; animation {d['animation_requirements']}",
                  f"  Existing elements in this segment (kept unchanged): {'; '.join(d['existing_layers']) or '-'}"]
        if d["existing_technique"]:
            lines.append(f"  KEPT UNCHANGED: existing technique '{d['existing_technique']}' carries this segment; no AI image replaces it.")
        if d["selected_category"] == "K":
            lines.append("  KEPT UNCHANGED: the current visual continues.")
        if d["combination"]:
            c = d["combination"]
            lines.append(f"  COMBINATION: {c['mode']} - base {c['base']} + {', '.join(c['layers'])}. {c['note']}")
        if d["sensitive"]:
            lines.append("  Sensitive: indirect, non-graphic imagery only; nothing of the act is shown.")
        for w in d["warnings"]:
            lines.append(f"  Warning: {w}")
        lines.append("")
        clock += s["seconds"]
    generated = [i["decision"] for i in plan["segments"] if i["decision"]["reconstruction_status"] == "needs_generation"]
    lines += [f"New images planned: {len(generated)}; estimated EUR {sum(d['estimated_generation_cost_eur'] for d in generated):.3f}.", ""]
    lines.append("Inspector findings: " + ("none" if not plan["inspection"] else ""))
    lines += [f"  {i['severity']:6} {i['check']} {i['segment']}: {i['why']} -> {i['fix']}" for i in plan["inspection"]]
    return "\n".join(lines) + "\n"
