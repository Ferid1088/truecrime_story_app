"""What makes the screenplay a drama and not a narration: the narrator's share of the spoken words and the number of voices that speak besides the narrator."""

from __future__ import annotations

import re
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


def cast_problems(script: Script, cfg) -> list[str]:
    """Every character except the narrator is voiced by a voice of the drama's language pool (config audiodrama.voices_by_language), never by another voice."""
    allowed = {v.id: v.name for v in cfg.pool(script.language)}
    return [f"{c.key} is cast with {c.voice_name or c.voice_id}, which is not in the {script.language} voice pool (use one of: {', '.join(allowed.values())})"
            for c in script.characters.values() if not c.is_narrator and c.voice_id not in allowed]


def assign_voices(script: Script, cfg, gender_of: dict[str, str] | None = None) -> dict[str, str]:
    """The cast from the language's pool: the roles that speak most get the first voices of the pool, each of the gender the writer gave the role (the gender of the voice it chose, `gender_of`
    for a voice that is not in the pool). A voice is given to a second role only when the two never speak in the same scene. Returns role -> voice id; the narrator keeps his voice."""
    ranking = cfg.pool(script.language)
    by_id = {v.id: v for v in ranking}
    genders = {**(gender_of or {}), **{v.id: v.gender for v in ranking}}
    words = words_by_role(script.lines(), script)
    scenes: dict[str, set[str]] = {}
    for scene in script.scenes:
        for item in scene.items:
            if isinstance(item, Line):
                scenes.setdefault(item.speaker, set()).add(scene.id)
    roles = sorted((c for c in script.characters.values() if not c.is_narrator), key=lambda c: -words.get(c.key, 0))
    given: dict[str, str] = {}
    for role in roles:
        gender = genders.get(role.voice_id, "male")
        pool = [v for v in ranking if v.gender == gender] or ranking
        free = [v for v in pool if v.id not in given.values()]
        usable = [v for v in pool if not any(given[o] == v.id and scenes.get(o, set()) & scenes.get(role.key, set()) for o in given)]
        choice = (free or usable or [None])[0]
        if choice is None:
            raise ValueError(f"no voice of the pool is free for {role.key}: every {gender} voice speaks in its scenes")
        given[role.key] = choice.id
    assert all(v in by_id for v in given.values())
    return given


def recast_text(text: str, script: Script, given: dict[str, str], cfg) -> str:
    """The screenplay text with the Cast rows set to the voices of `given` (the role names and the descriptions stay)."""
    by_id = {v.id: v for v in cfg.pool(script.language)}
    old = {c.key: (c.voice_name, c.voice_id) for c in script.characters.values()}
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if re.match(r"^[=\-─]{4,}\s*$", line.strip()):
            break
        for role, voice_id in given.items():
            name, previous = old[role]
            if line.startswith(f"{role}  ") and previous in line:
                lines[index] = line.replace(previous, voice_id, 1).replace(name + " ", by_id[voice_id].name + " ", 1)
    return "\n".join(lines)


_MARKS = re.compile(r"[،,.؟?!…—–:;]+")


def punctuation_problems(lines: list[Line], cfg) -> list[str]:
    """The punctuation a voice needs for rhythm: every line ends with a sentence mark, and no stretch between marks is long (a voice runs out of breath and flattens)."""
    rules = cfg.punctuation
    bare = [line for line in lines if not line.text.rstrip().endswith(tuple(rules.terminal))]
    long_run = [line for line in lines if any(len(part.split()) > rules.max_words_without_comma for part in _MARKS.split(line.text))]
    problems = []
    if len(bare) > rules.max_lines_without_terminal:
        problems.append(f"{len(bare)} line(s) end without a sentence mark ({rules.terminal}): " + "; ".join(f"“{line.text[-30:]}”" for line in bare[:4]))
    if long_run:
        problems.append(f"{len(long_run)} line(s) run more than {rules.max_words_without_comma} words without a comma or a stop: " + "; ".join(f"“{line.text[:40]}…”" for line in long_run[:4]) + " (add commas and stops where a person breathes)")
    return problems


def narrator_style(lines: list[Line], script: Script, cfg) -> dict:
    """The numbers of how written the narrator sounds: bookish markers per 100 words, the written «را», the average sentence length."""
    markers = cfg.narrator_style.bookish_markers.get(script.language, [])
    texts = [line.text for line in lines if script.characters[line.speaker].is_narrator]
    words = sum(len(t.split()) for t in texts)
    hits = sum(len(re.findall(rf"(?<![\w‌]){re.escape(m.strip())}(?![\w‌])", t)) for t in texts for m in markers)
    sentences = [part for t in texts for part in re.split(r"[.؟?!…]+", t) if part.split()]
    return {"words": words, "markers": hits, "markers_per_100_words": round(hits * 100 / words, 2) if words else 0.0, "ra": sum(t.split().count("را") for t in texts),
            "average_sentence_words": round(words / len(sentences), 1) if sentences else 0.0}


def narrator_problems(lines: list[Line], script: Script, cfg) -> list[str]:
    rules, now = cfg.narrator_style, narrator_style(lines, script, cfg)
    problems = []
    if now["markers_per_100_words"] > rules.max_markers_per_100_words:
        problems.append(f"the narrator uses bookish words ({now['markers_per_100_words']} per 100 words, at most {rules.max_markers_per_100_words:g}): tell it the way a person tells a friend")
    if now["ra"] > rules.max_formal_ra:
        problems.append(f"the narrator writes «را» {now['ra']} times: say «رو»")
    if now["average_sentence_words"] > rules.max_average_sentence_words:
        problems.append(f"the narrator's sentences average {now['average_sentence_words']} words, at most {rules.max_average_sentence_words:g}: shorter sentences")
    return problems


def act_problems(script: Script, first_line: int, cfg, target_words: int) -> list[str]:
    """What is wrong with the lines of one act (those after `first_line`): too much narrator, one person talking most of it, or far too short."""
    lines = script.lines()[first_line:]
    problems = []
    share = narrator_share(lines, script)
    if share > cfg.narrator_share_max:
        problems.append(f"the narrator has {share:.0%} of the spoken words of this act; at most {cfg.narrator_share_max:.0%}: give the events to the people in them as scenes and keep only short bridges for the narrator")
    problems += role_problems(lines, script, cfg.max_role_share)
    problems += cast_problems(script, cfg) + punctuation_problems(lines, cfg) + narrator_problems(lines, script, cfg)
    cutoffs = sum(1 for line in lines if line.unfinished)
    if len(lines) >= cfg.cutoff_check_min_lines and cutoffs * 100 / len(lines) < cfg.min_cutoffs_per_act_per_100_lines:
        problems.append(f"only {cutoffs} of {len(lines)} lines are cut off by the next voice; at least {cfg.min_cutoffs_per_act_per_100_lines:g} per 100 lines: in the tense moments (questioning, argument, panic) one person cuts the other off "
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
    if lines and sum(1 for line in lines if line.unfinished) * 100 / len(lines) < cfg.min_cutoffs_per_100_lines:
        problems.append(f"fewer than {cfg.min_cutoffs_per_100_lines:g} lines per 100 are cut off by the next voice")
    return problems + role_problems(lines, script, cfg.max_role_share) + cast_problems(script, cfg)
