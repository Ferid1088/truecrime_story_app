"""What makes the screenplay a drama and not a narration: the narrator's share of the spoken words and the number of voices that speak besides the narrator."""

from __future__ import annotations

from collections import Counter

from app.audiodrama.models import Line, Script


def words_by_role(lines: list[Line], script: Script) -> Counter:
    counts: Counter = Counter()
    for line in lines:
        counts[line.speaker] += len(line.text.split())
    return counts


def narrator_share(lines: list[Line], script: Script) -> float:
    counts = words_by_role(lines, script)
    total = sum(counts.values())
    narrator = sum(n for role, n in counts.items() if script.characters[role].is_narrator)
    return narrator / total if total else 0.0


def speaking_roles(lines: list[Line], script: Script) -> list[str]:
    return [role for role in words_by_role(lines, script) if not script.characters[role].is_narrator]


def role_problems(lines: list[Line], script: Script, role_max: float) -> list[str]:
    counts = words_by_role(lines, script)
    total = sum(counts.values())
    return [f"{role} has {n / total:.0%} of the spoken words; at most {role_max:.0%} for one person: let the other people of the scene speak and act" for role, n in counts.items()
            if not script.characters[role].is_narrator and total and n / total > role_max]


def act_problems(script: Script, first_line: int, cfg, target_words: int) -> list[str]:
    """What is wrong with the lines of one act (those after `first_line`): too much narrator, one person talking most of it, or far too short."""
    lines = script.lines()[first_line:]
    problems = []
    share = narrator_share(lines, script)
    if share > cfg.narrator_share_max:
        problems.append(f"the narrator has {share:.0%} of the spoken words of this act; at most {cfg.narrator_share_max:.0%}: give the events to the people in them as scenes and keep only short bridges for the narrator")
    problems += role_problems(lines, script, cfg.max_role_share)
    cutoffs = sum(1 for line in lines if line.unfinished)
    if len(lines) >= cfg.cutoff_check_min_lines and cutoffs * 100 / len(lines) < cfg.min_cutoffs_per_100_lines:
        problems.append(f"only {cutoffs} of {len(lines)} lines are cut off by the next voice; at least {cfg.min_cutoffs_per_100_lines:g} per 100 lines: in the tense moments (questioning, argument, panic) one person cuts the other off "
                        "(the line ends with a dash and the next person starts mid-thought)")
    words = sum(len(line.text.split()) for line in lines)
    if words < cfg.min_act_words_share * target_words:
        problems.append(f"the act has {words} spoken words; it needs about {target_words} (at least {round(cfg.min_act_words_share * target_words)}): play more of the story as scenes")
    return problems


def drama_problems(script: Script, cfg) -> list[str]:
    lines = script.lines()
    roles = speaking_roles(lines, script)
    problems = []
    if len(roles) < cfg.min_speaking_roles:
        problems.append(f"only {len(roles)} voices speak besides the narrator; at least {cfg.min_speaking_roles}")
    if narrator_share(lines, script) > cfg.narrator_share_max:
        problems.append("the narrator has more than the allowed share of the spoken words of the drama")
    return problems + role_problems(lines, script, cfg.max_role_share)
