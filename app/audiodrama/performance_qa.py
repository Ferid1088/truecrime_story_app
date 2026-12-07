"""Checks of the performance of a drama (only for a drama that has performance markers): a monotone reading, characters that never hesitate, one perspective everywhere, no sounds that are no word."""

from __future__ import annotations

import statistics
from collections import Counter

from app.audiodrama.models import Finding, Script
from app.audiodrama.performance import count_fillers, filler_target, resolve
from app.audiodrama.settings import AudioDramaConfig


def performance_findings(script: Script, cfg: AudioDramaConfig) -> list[Finding]:
    lines = script.lines()
    if not any(line.marked for line in lines):
        return []
    checks, found = cfg.performance.checks, []
    speeds: dict[str, list[float]] = {}
    for line in lines:
        speeds.setdefault(line.speaker, []).extend(p.speed for p in resolve(line, cfg) if p.kind == "speech")
    every = [v for values in speeds.values() for v in values]
    if len(every) > 1 and statistics.pstdev(every) < checks.min_speed_spread:
        found.append(Finding("monotone_speed", None, f"the speeds of all segments differ by only {statistics.pstdev(every):.3f} (standard deviation); at least {checks.min_speed_spread:g}: everybody talks at the same pace", "none"))
    means = {role: statistics.mean(v) for role, v in speeds.items() if v and not script.characters[role].is_narrator}
    if len(means) > 1 and max(means.values()) - min(means.values()) < checks.min_role_speed_difference:
        found.append(Finding("same_speed_for_every_role", None, f"the fastest and the slowest role differ by {max(means.values()) - min(means.values()):.3f} in mean speed; at least {checks.min_role_speed_difference:g}", "none"))
    found += _fillers(script, cfg)
    found += _perspectives(script, cfg)
    sounds = sum(1 for line in lines for seg in line.segments if seg.kind == "sound")
    if sounds * 100 / len(lines) < checks.min_nonverbal_per_100_lines:
        found.append(Finding("no_nonverbal_sounds", None, f"{sounds} sounds that are no word in {len(lines)} lines; at least {checks.min_nonverbal_per_100_lines:g} per 100", "none"))
    moving = sum(1 for line in lines if sum(1 for seg in line.segments if seg.kind == "speech") > 1)
    if moving / len(lines) < checks.min_segment_lines_share:
        found.append(Finding("delivery_never_changes", None, f"only {moving} of {len(lines)} lines change their delivery inside the sentence; at least {checks.min_segment_lines_share:.0%}", "none"))
    return found


def grief_deliveries(cfg: AudioDramaConfig) -> set[str]:
    """The deliveries the state chain gives to grief, tears and anger on top of grief (the classes of config states that ask for grief or tears)."""
    return {c.delivery for c in cfg.states.classes if any(k in c.when for k in ("G_min", "T_min"))}


def _fillers(script: Script, cfg: AudioDramaConfig) -> list[Finding]:
    """An unsure line without a filler, and a character whose fillers are far from what the traits ask for."""
    checks, rate, found = cfg.performance.checks, cfg.performance.filler_rate, []
    if not cfg.performance.fillers.get(script.language):
        return []
    for line in script.lines():
        unsure = any(s.kind == "speech" and s.delivery == "unsure" for s in line.segments) or any(w in line.tone for w in checks.unsure_tone_words)
        grieving = bool(line.segments) and line.segments[0].delivery in grief_deliveries(cfg)       # a grieving person hesitates in broken sentences, not in fillers
        if unsure and not grieving and not script.characters[line.speaker].is_narrator and count_fillers(line.text, cfg, script.language) == 0:
            found.append(Finding("unsure_without_filler", line.id, "an unsure person who never hesitates in words (no filler)", "none"))
    for role, character in script.characters.items():
        if character.is_narrator:
            continue
        mine = [line for line in script.lines() if line.speaker == role]
        words = sum(len(line.text.split()) for line in mine)
        if words < 60:
            continue
        actual = sum(count_fillers(line.text, cfg, script.language) for line in mine) * 100 / words
        target = filler_target(cfg.profile_of(character.profile), cfg)
        grieving = sum(1 for line in mine if line.segments and line.segments[0].delivery in grief_deliveries(cfg)) / len(mine) > checks.grief_share_no_filler
        too_few = actual < rate.tolerance * target and target >= rate.min_checked_per_100_words and not grieving       # a grieving person breaks sentences instead of saying fillers
        if too_few or actual > target / rate.tolerance:
            found.append(Finding("filler_rate", None, f"{role}: {actual:.1f} fillers per 100 words, the traits ask for {target:.1f} (within x{rate.tolerance:g} .. x{1 / rate.tolerance:g})", "none"))
    return found


def _perspectives(script: Script, cfg: AudioDramaConfig) -> list[Finding]:
    found = []
    for scene in script.scenes:
        spoken = [line for line in scene.items if hasattr(line, "speaker") and not script.characters[line.speaker].is_narrator]
        if len(spoken) < 6:
            continue
        used = Counter((line.perspective or script.characters[line.speaker].perspective) for line in spoken)
        top, count = used.most_common(1)[0]
        if count / len(spoken) > cfg.performance.checks.max_same_perspective_share:
            found.append(Finding("same_perspective", spoken[0].id, f"{scene.id}: {count} of {len(spoken)} voices stand at «{top}»: a scene with people in different places sounds flat", "none"))
    return found
