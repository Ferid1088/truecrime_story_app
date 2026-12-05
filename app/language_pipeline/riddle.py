"""The Poirot structure of a narrative style with a riddle (owner decision 2026-12-05): what a plan must hold, and where a name may first appear in a text. Deterministic."""

from __future__ import annotations

import re

from app.core.ai_config import ai_config


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _starts(acts: list[dict]) -> dict[str, float]:
    """The share of the film's words that comes before each act."""
    total = sum(max(int(a.get("target_words") or 0), 0) for a in acts) or 1
    before, out = 0, {}
    for act in acts:
        out[str(act.get("id"))] = before / total
        before += max(int(act.get("target_words") or 0), 0)
    return out


def plan_issues(plan: dict, solved: bool) -> list[str]:
    """What the plan lacks of the Poirot structure (empty: nothing); each line is also sent back to the director when it is asked again."""
    cfg = ai_config.language_pipeline.riddle
    acts = plan.get("acts") or []
    if not acts:
        return []
    starts, issues = _starts(acts), []
    question = _norm(plan.get("central_question"))
    if not question:
        issues.append("central_question is missing: one concrete, beautifully put question")
    if not str(plan.get("last_answer") or "").strip():
        issues.append("last_answer is missing: the sentence for what the listener finally understands in the last minutes")
    names = [n for n in plan.get("withheld_names") or [] if isinstance(n, dict)]
    roles = {n.get("role") for n in names}
    if "victim" not in roles:
        issues.append("withheld_names has no victim: the victim is named in act 2 at the earliest")
    if solved and "culprit" not in roles:
        issues.append("withheld_names has no culprit although the case is solved")
    for entry in names:
        act, role = str(entry.get("reveal_act")), entry.get("role")
        if act not in starts or not str(entry.get("name") or "").strip():
            issues.append(f"withheld_names entry {entry.get('name')!r} has no valid name or reveal_act")
        elif role == "culprit" and starts[act] < cfg.culprit_reveal_min_share:
            issues.append(f"{entry['name']} (culprit) is named in {act}, which starts at {starts[act]:.0%} of the words; it must start at {cfg.culprit_reveal_min_share:.0%} or later")
        elif role == "victim" and (starts[act] > cfg.victim_reveal_max_share or act == str(acts[0].get("id"))):
            issues.append(f"{entry['name']} (victim) is named in {act}; it must be act 2 at the earliest and start at {cfg.victim_reveal_max_share:.0%} of the words at the latest")
    if solved and question:
        late = [a for a in acts if starts[str(a.get("id"))] >= cfg.culprit_reveal_min_share]
        if not any(question in {_norm(x) for x in a.get("resolved_loops") or []} for a in late):
            issues.append(f"no act that starts at {cfg.culprit_reveal_min_share:.0%} or later holds central_question word for word in its resolved_loops")
    for act in acts[:-1]:
        if not act.get("open_loops"):
            issues.append(f"{act.get('id')} opens no question: every act but the last ends on a door left open")
    opened: set[str] = set()
    answered: set[str] = set()
    for act in acts[:-1]:
        opened |= {_norm(q) for q in act.get("open_loops") or []}
        answered |= {_norm(q) for q in act.get("resolved_loops") or []}
        if len(opened - answered) < cfg.min_open_questions:
            issues.append(f"after {act.get('id')} only {len(opened - answered)} questions are open; there must be at least {cfg.min_open_questions} at every point before the last act")
            break
    return issues


def name_leaks(plan: dict, text: str) -> list[str]:
    """The names of the plan's withheld_names that stand in an act before their reveal_act (counted, in the text's own act markers)."""
    cfg = ai_config.language_pipeline.riddle
    order = [str(a.get("id")) for a in plan.get("acts") or []]
    parts = re.split(r"\[\[ACT:([^\]]+)\]\]", text or "")
    by_act = {parts[i]: parts[i + 1] for i in range(1, len(parts) - 1, 2)}
    leaks = []
    for entry in plan.get("withheld_names") or []:
        if not isinstance(entry, dict) or str(entry.get("reveal_act")) not in order:
            continue
        reveal = order.index(str(entry["reveal_act"]))
        pieces = [p for p in re.split(r"\s+", str(entry.get("name") or "")) if len(p) >= cfg.min_name_chars]
        for act in order[:reveal]:
            seen = [p for p in pieces if re.search(rf"\b{re.escape(p)}\b", by_act.get(act, ""))]
            if seen:
                leaks.append(f"{entry['name']} ({entry.get('role')}) is named in {act} ({', '.join(seen)}); the plan names this person from {entry['reveal_act']} on")
    return leaks
