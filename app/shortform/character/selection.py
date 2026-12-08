"""The candidate sequences of a speaker-tagged timeline and the choice of the five: every run of consecutive turns that holds a character turn and fits the length is scored by the rubric; the five
that together score highest without sharing a turn are chosen (an exact search over non-overlapping runs), then the pairs are compared for differentiation and a Short that repeats another is dropped.
When fewer than five qualify, that is reported with the reasons; nothing is made up to fill the number."""

from __future__ import annotations

import bisect
from dataclasses import dataclass, field

from app.shortform.character.rubric import Candidate, Rubric, words
from app.shortform.character.settings import CharacterShortsConfig, settings
from app.shortform.character.timeline import SpeakerTimeline


@dataclass
class Selection:
    chosen: list[Candidate]
    considered: list[Candidate]
    requested: int
    flags: list[str] = field(default_factory=list)

    @property
    def shortfall(self) -> int:
        return max(0, self.requested - len(self.chosen))


def windows(timeline: SpeakerTimeline, cfg: CharacterShortsConfig | None = None) -> list[Candidate]:
    """Every run of consecutive turns that contains a character turn and lasts between the configured bounds; a turn is never cut."""
    cfg = cfg or settings()
    turns, out = timeline.turns, []
    for i in range(len(turns)):
        for j in range(i, len(turns)):
            if turns[j].end - turns[i].start > cfg.seconds.max:
                break
            run = turns[i:j + 1]
            if turns[j].end - turns[i].start >= cfg.seconds.min and any(t.kind == "character" for t in run):
                out.append(Candidate(run, i, j))
    return out


def similarity(a: Candidate, b: Candidate, cfg: CharacterShortsConfig) -> float:
    d = cfg.differentiation
    sa, sb = {t.speaker for t in a.characters}, {t.speaker for t in b.characters}
    wa, wb = set(words(" ".join(t.text for t in a.turns))), set(words(" ".join(t.text for t in b.turns)))
    return (d.same_opening_kind * (a.turns[0].kind == b.turns[0].kind) + d.same_speakers * len(sa & sb) / max(1, len(sa | sb)) + d.same_words * len(wa & wb) / max(1, len(wa | wb)))


def best_set(pool: list[Candidate], count: int) -> list[Candidate]:
    """The set of at most `count` runs that share no turn and have the highest summed total (weighted interval scheduling with a cap on the number)."""
    ordered = sorted(pool, key=lambda c: c.stop)
    stops = [c.stop for c in ordered]
    previous = [bisect.bisect_left(stops, c.begin) for c in ordered]          # runs ending before this one begins
    best = [[(0.0, [])] * (len(ordered) + 1) for _ in range(count + 1)]
    for k in range(1, count + 1):
        for n in range(1, len(ordered) + 1):
            skip = best[k][n - 1]
            take = (best[k - 1][previous[n - 1]][0] + ordered[n - 1].total, best[k - 1][previous[n - 1]][1] + [ordered[n - 1]])
            best[k][n] = take if take[0] > skip[0] else skip
    return best[count][len(ordered)][1]


def choose(timeline: SpeakerTimeline, cfg: CharacterShortsConfig | None = None, count: int | None = None) -> Selection:
    cfg = cfg or settings()
    count = count or cfg.count
    rubric = Rubric(timeline, cfg)
    considered = [rubric.score(c) for c in windows(timeline, cfg)]
    banned: dict[tuple[int, int], str] = {}
    flags: list[str] = []
    while True:
        for c in considered:                                    # a run's differentiation belongs to the set it is compared with: start each round from scratch
            c.scores["differentiation"], c.notes["differentiation"] = 1.0, "not yet compared with the other chosen Shorts"
            rubric.total(c)
            if (c.begin, c.stop) in banned:
                c.rejected.append(banned[(c.begin, c.stop)])
        pool = [c for c in considered if not c.rejected and (c.begin, c.stop) not in banned]
        chosen = sorted(best_set(pool, count), key=lambda c: c.begin)
        for c in chosen:
            others = [similarity(c, o, cfg) for o in chosen if o is not c]
            c.scores["differentiation"] = round(1.0 - max(others, default=0.0), 3)
            c.notes["differentiation"] = f"most similar other chosen Short: {max(others, default=0.0):.2f}"
            rubric.total(c)
        weak = [c for c in chosen if c.scores["differentiation"] < cfg.differentiation.min or c.rejected]
        if not weak:
            break
        worst = min(weak, key=lambda c: (c.scores["differentiation"], c.total))
        banned[(worst.begin, worst.stop)] = f"dropped from the set: repeats another chosen Short (differentiation {worst.scores['differentiation']:.2f}) or fell under a floor"
    if len(chosen) < count:
        reasons = sorted({r for c in considered for r in c.rejected})
        flags.append(f"only {len(chosen)} of {count} Shorts are supported by this documentary's character-driven sequences; nothing was made up to fill the number")
        flags += [f"candidate runs were rejected for: {r}" for r in reasons[:6]]
    covered = {t.id for c in considered for t in c.turns}
    flags += [f"{t.id} ({t.speaker}, {t.seconds:.0f} s): no run of turns around it fits {cfg.seconds.min:.0f}-{cfg.seconds.max:.0f} s without cutting a turn" for t in timeline.turns if t.kind == "character" and t.id not in covered]
    if not timeline.has_speakers():
        flags.append("the documentary carries no speaker metadata (no first-person character turns): no character-driven Short can be made")
    return Selection(chosen, considered, count, flags)
