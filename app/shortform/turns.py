"""The two Shorts of a film (owner rule 2026-12-09): each is cut from the film's own takes, the narrator's and the first-person turns of the people, and is closed by the narrator's line that sends the viewer
to the full film and the channel. No story is written for a Short.

`film_timeline` reads a finished film's production script (its subtitle cues with their real times, the speaker labels of the people, the beats) as a speaker-tagged timeline: a person's turn is a run of cues
under one speaker label, the narrator's turns are the rest, cut at sentence ends. `choose` scores every run of turns that holds the narrator and a person (the rubric of `character`), keeps those that pass the
film's own gate (no withheld name before its act, in a turn or a label) and searches the best PAIR that is really different: no turn in common, far apart in the film, almost no shared words, another opening
and other people. The pair is chosen on the English film; `window_of` finds the same Short in another language's film by the first-person turns it is built around (the adapted films keep their beats and
people), and refuses with the reason when that film does not tell them."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import combinations

from app.core.ai_config import ai_config
from app.documentary import film_integrity as FI
from app.shortform.character import selection as CS
from app.shortform.character.rubric import Candidate, Rubric, words
from app.shortform.character.settings import CharacterShortsConfig
from app.shortform.character.settings import settings as character_settings
from app.shortform.character.timeline import Role, SpeakerTimeline, Turn

_SENTENCE_END = re.compile(r"[.!?…؟。]['\"»”’)\]]*$")
BEFORE_THE_FILM = "OPENING"


class NoPair(RuntimeError):
    """The film does not hold two really different Shorts that use the narrator and the people; the reasons are in the message."""


class DerivationError(RuntimeError):
    """The film of this language does not tell the Short's first-person turns the way the English master does."""


@dataclass
class Pick:
    """One chosen Short: the first-person turns it is built around and how many narrator turns lead into and out of them (a language's film is cut from these, not from times)."""

    key: str
    anchors: list[str]
    lead: int
    tail: int
    start: float
    end: float
    total: float
    scores: dict[str, float]
    opening: str
    people: list[str]
    flags: list[str] = field(default_factory=list)

    def spec(self) -> dict:
        return {"anchors": self.anchors, "lead": self.lead, "tail": self.tail}


def closing_text(language: str) -> str:
    """The narrator's closing line of a Short in a language, with the language's channel name in it."""
    return ai_config.short_form.turns.closing[language].format(brand=ai_config.channels[language].name)


# -- the film as turns ------------------------------------------------------------------------------------------------
def _spans(script: dict) -> list[tuple[float, float, str]]:
    """The film's speaker labels as (start, end, label) with the pieces the subscribe card cut out joined again."""
    gap = ai_config.audiodrama_settings().film_perspective.speaker_labels.merge_gap_s
    spans: list[list] = []
    for o in sorted((o for o in script.get("overlays") or [] if o.get("kind") == "speaker"), key=lambda o: o["start"]):
        if spans and spans[-1][2] == o["text"] and o["start"] - spans[-1][1] <= gap:
            spans[-1][1] = max(spans[-1][1], o["end"])
        else:
            spans.append([o["start"], o["end"], o["text"]])
    return [(a, b, t) for a, b, t in spans]


def _beat_at(beats: list[dict], t: float) -> str:
    started = [b for b in beats if b["start"] <= t]
    return started[-1]["beat_id"] if started else BEFORE_THE_FILM


def film_timeline(script: dict, language: str) -> SpeakerTimeline:
    """The speaker timeline of a finished film from its production script. A turn's id is its beat and its place among the turns of its kind in that beat ("B07:c1"); the first-person turns have the
    same ids in every language's film because the adapted films keep the beats and the people."""
    cfg, narrator = ai_config.short_form.turns, character_settings().narrator_key
    beats = sorted(script.get("beats") or [], key=lambda b: b["start"])
    spans = _spans(script)
    cues = sorted((c for c in script.get("subtitles") or [] if str(c.get("text") or "").strip()), key=lambda c: c["start"])
    labelled = [(c, next((t for a, b, t in spans if a <= (c["start"] + c["end"]) / 2 <= b), None)) for c in cues]
    groups: list[list] = []
    for cue, label in labelled:
        last = groups[-1] if groups else None
        if last is not None and last[0] == label and (label is not None or not _closes(last, cue, cfg)):
            last[1].append(cue)
        else:
            groups.append([label, [cue]])
    turns: list[Turn] = []
    count: dict[tuple[str, str], int] = {}
    for label, run in groups:
        beat, kind = _beat_at(beats, run[0]["start"]), "character" if label else "narrator"
        count[(beat, kind)] = count.get((beat, kind), 0) + 1
        turns.append(Turn(f"{beat}:{'c' if label else 'n'}{count[(beat, kind)]}", label or narrator, kind, "", " ".join(str(c["text"]).strip() for c in run), float(run[0]["start"]), float(run[-1]["end"]),
                          source_type="performed_reading" if label else "narration", scene=beat))
    cast = [Role(narrator, "", "narrator")] + [Role(label, "", "character", sorted({w for w in words(label) if len(w) >= 4})) for label in dict.fromkeys(t.speaker for t in turns if t.kind == "character")]
    return SpeakerTimeline(language, "", turns, cast)


def _closes(run: list, cue: dict, cfg) -> bool:
    """A narrator's run of cues ends at the first sentence end once it is long enough, or at a pause."""
    first, last = run[1][0], run[1][-1]
    pause = cue["start"] - last["end"] > cfg.narrator_gap_seconds
    sentence = bool(_SENTENCE_END.search(str(last["text"]).strip())) and last["end"] - first["start"] >= cfg.narrator_turn_seconds
    return pause or sentence


# -- the gate -----------------------------------------------------------------------------------------------------------
def gate_issues(turns: list[Turn], names: dict[str, int], acts: dict[str, int], written: dict[str, str] | None = None) -> list[str]:
    """The Poirot rule for a Short (the film's own gate): a turn's words and the label of its speaker are checked against the act of the beat they come from."""
    found = []
    for t in turns:
        for name, reveal in FI.text_issues(f"{t.text} {t.speaker if t.kind == 'character' else ''}", acts.get(t.scene, 0), names, written):
            found.append(f"{t.id}: «{name}» is said before act {reveal} reveals it")
    return found


# -- the choice ---------------------------------------------------------------------------------------------------------
def _overlap(a: Candidate, b: Candidate) -> float:
    wa, wb = set(words(" ".join(t.text for t in a.turns))), set(words(" ".join(t.text for t in b.turns)))
    return len(wa & wb) / max(1, len(wa | wb))


def _opening(c: Candidate, count: int) -> str:
    return " ".join(words(c.turns[0].text)[:count])


def _people(c: Candidate) -> frozenset[str]:
    return frozenset(t.speaker for t in c.characters)


def different_reasons(a: Candidate, b: Candidate, cfg=None) -> list[str]:
    """Why two Shorts are not really different (empty: they are): a turn in common or an overlap in time, too close in the film, shared words, the same opening."""
    cfg = cfg or ai_config.short_form.turns
    first, second = sorted((a, b), key=lambda c: c.start)
    reasons = []
    if a.ids() & b.ids() or first.end > second.start:
        reasons.append("they share a turn or overlap in time")
    elif second.start - first.end < cfg.min_gap_seconds:
        reasons.append(f"they lie {second.start - first.end:.0f} s apart in the film (at least {cfg.min_gap_seconds:.0f} s)")
    if (share := _overlap(a, b)) > cfg.max_word_overlap:
        reasons.append(f"they share {share:.0%} of their words (at most {cfg.max_word_overlap:.0%})")
    if _opening(a, cfg.opening_words) == _opening(b, cfg.opening_words):
        reasons.append("they open with the same words")
    return reasons


def candidates(timeline: SpeakerTimeline, names: dict[str, int], acts: dict[str, int], written: dict[str, str] | None = None,
               cfg: CharacterShortsConfig | None = None, available: set[str] | None = None) -> tuple[list[Candidate], list[str]]:
    """The scored runs of turns that may be a Short (the narrator and a person speak, the rubric's floors hold, the film's gate is clean) and why the others were left out.
    `available` (the first-person turns the film of the language to be made holds) leaves out a run that has a turn the language's film does not tell."""
    cfg = cfg or character_settings()
    rubric, left_out, kept = Rubric(timeline, cfg), {}, []
    for c in CS.windows(timeline, cfg):
        rubric.score(c)
        missing = [] if available is None else [t.id for t in c.characters if t.id not in available]
        problems = (c.rejected or ([] if any(t.kind == "narrator" for t in c.turns) else ["no narrator turn: a Short uses the narrator and the people"])
                    or ([f"the language's film has no first-person turn {missing[0]}"] if missing else []) or gate_issues(c.turns, names, acts, written))
        if problems:
            left_out[problems[0]] = left_out.get(problems[0], 0) + 1
        else:
            kept.append(c)
    return sorted(kept, key=lambda c: (-c.total, c.start)), [f"{n} run(s): {why}" for why, n in sorted(left_out.items(), key=lambda kv: -kv[1])[:6]]


def choose(timeline: SpeakerTimeline, names: dict[str, int], acts: dict[str, int], written: dict[str, str] | None = None, available: set[str] | None = None) -> list[Pick]:
    """The two Shorts: of the best-scored runs, the pair with the highest summed score that is really different (`different_reasons`) and, when the film has more than one person, tells different people."""
    cfg, character = ai_config.short_form.turns, character_settings()
    kept, left_out = candidates(timeline, names, acts, written, character, available)
    if not timeline.has_speakers():
        raise NoPair("the film has no first-person turns of people (it is told by the narrator alone): a Short needs the narrator and a person")
    pool = kept[:cfg.pool]
    pairs = [(a, b) for a, b in combinations(pool, 2) if not different_reasons(a, b, cfg)]
    if not pairs:
        why = "; ".join(left_out) or "every pair of the best runs is too alike"
        raise NoPair(f"{len(kept)} runs of turns could be a Short, but no two of them are really different (not within {cfg.min_gap_seconds:.0f} s of each other, at most {cfg.max_word_overlap:.0%} shared words, other opening); left out: {why}")
    distinct = [p for p in pairs if _people(p[0]) != _people(p[1])]
    chosen = max(distinct or pairs, key=lambda p: (p[0].total + p[1].total, -min(p[0].start, p[1].start)))
    ordered = sorted(chosen, key=lambda c: c.start)
    flags = [] if distinct else ["both Shorts are told by the same people: the film has no other pair"]
    return [_pick(f"C{n}", c, timeline, flags) for n, c in enumerate(ordered, 1)]


def _pick(key: str, c: Candidate, timeline: SpeakerTimeline, flags: list[str]) -> Pick:
    anchors = [t.id for t in c.characters]
    first, last = c.turns.index(c.characters[0]), len(c.turns) - 1 - c.turns[::-1].index(c.characters[-1])
    return Pick(key, anchors, first, len(c.turns) - 1 - last, c.start, c.end, c.total, dict(c.scores), " ".join(c.turns[0].text.split()[:14]), sorted({t.speaker for t in c.characters}), [*c.flags, *flags])


# -- the same Short in another language ---------------------------------------------------------------------------------
def window_of(timeline: SpeakerTimeline, spec: dict, names: dict[str, int], acts: dict[str, int], written: dict[str, str] | None = None) -> list[Turn]:
    """The turns of a Short in this language's film: from the first to the last of its first-person turns, with up to `lead` turns before and `tail` after (fewer when the film's turns are longer, so the
    Short keeps its length); refused when a first-person turn is missing, the Short does not fit the length, or its words fail the film's gate."""
    character = character_settings()
    index = {t.id: i for i, t in enumerate(timeline.turns)}
    missing = [a for a in spec["anchors"] if a not in index or timeline.turns[index[a]].kind != "character"]
    if missing:
        raise DerivationError(f"the {timeline.language} film has no first-person turn {missing}: it does not tell the same people at the same places as the English master")
    first, last = min(index[a] for a in spec["anchors"]), max(index[a] for a in spec["anchors"])
    lead, tail = spec["lead"], spec["tail"]

    def run() -> list[Turn]:
        return timeline.turns[max(0, first - lead):min(len(timeline.turns), last + tail + 1)]

    while (lead or tail) and run()[-1].end - run()[0].start > character.seconds.max:
        lead, tail = (lead - 1, tail) if lead >= tail else (lead, tail - 1)
    turns = run()
    seconds = turns[-1].end - turns[0].start
    if not character.seconds.min <= seconds <= character.seconds.max:
        raise DerivationError(f"the {timeline.language} Short would last {seconds:.0f} s; it must last {character.seconds.min:.0f} to {character.seconds.max:.0f} s")
    if problems := gate_issues(turns, names, acts, written):
        raise DerivationError("; ".join(problems[:4]))
    return turns


def bounds(timeline: SpeakerTimeline, turns: list[Turn], cfg: CharacterShortsConfig | None = None) -> tuple[float, float]:
    """Where the film's audio is cut: a little before the first turn and after the last, never more than half the silence to the neighbouring turn (no word of another speaker is heard)."""
    cfg = cfg or character_settings()
    s, all_turns = cfg.seconds, timeline.turns
    i, j = all_turns.index(turns[0]), all_turns.index(turns[-1])
    start = turns[0].start - (min(s.lead, (turns[0].start - all_turns[i - 1].end) / 2) if i > 0 else s.lead)
    end = turns[-1].end + (min(s.tail, (all_turns[j + 1].start - turns[-1].end) / 2) if j + 1 < len(all_turns) else s.tail)
    return max(0.0, start), end
