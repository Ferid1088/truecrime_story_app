"""The scored rubric of a candidate sequence: the ten criteria of the owner brief, each 0..1 with a plain-words note, and the hard rule that a Short holds at least one meaningful first-person
character contribution. The scores are deterministic from the words, the delivery tags and the metadata of the turns (the weights, floors and word lists are in config/parameters/character_shorts.json);
a criterion that needs material the timeline does not carry (the film's visual plan) is capped and says so."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.shortform.character.settings import CharacterShortsConfig, settings
from app.shortform.character.timeline import SpeakerTimeline, Turn

_WORD = re.compile(r"[\w']+")


def words(text: str) -> list[str]:
    return [w.lower() for w in _WORD.findall(text)]


def hits(text: str, vocabulary: list[str]) -> int:
    """How many of the vocabulary's words or phrases the text holds (each counted once)."""
    lowered = " " + " ".join(words(text)) + " "
    return sum(1 for v in vocabulary if f" {v.lower()} " in lowered or (" " in v and v.lower() in text.lower()))


@dataclass
class Candidate:
    turns: list[Turn]
    begin: int                              # index of the first turn in the timeline
    stop: int                               # index of the last turn
    scores: dict[str, float] = field(default_factory=dict)
    notes: dict[str, str] = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)
    total: float = 0.0

    @property
    def start(self) -> float:
        return self.turns[0].start

    @property
    def end(self) -> float:
        return self.turns[-1].end

    @property
    def seconds(self) -> float:
        return self.end - self.start

    @property
    def pattern(self) -> str:
        return "→".join("N" if t.kind == "narrator" else "C" for t in self.turns)

    @property
    def characters(self) -> list[Turn]:
        return [t for t in self.turns if t.kind == "character"]

    def ids(self) -> set[str]:
        return {t.id for t in self.turns}


class Rubric:
    def __init__(self, timeline: SpeakerTimeline, cfg: CharacterShortsConfig | None = None):
        self.timeline, self.cfg = timeline, cfg or settings()
        self.sig = self.cfg.signals

    def meaningful(self, turn: Turn) -> float:
        """The value of one character turn, 0 when it is only decoration: long enough, in the first person, and carrying an observation, a discovery, a feeling or an investigative fact."""
        count = len(words(turn.text))
        first_person = hits(turn.text, self.sig.first_person) > 0
        value = hits(turn.text, self.sig.value_words) + hits(turn.text, self.sig.emotion_words)
        if count < self.cfg.min_character_words or not first_person or value == 0:
            return 0.0
        return min(1.0, 0.45 + 0.1 * min(value, 4) + 0.15 * min(count / 30, 1.0))

    def hook_strength(self, c: Candidate) -> tuple[float, str]:
        first = c.turns[0]
        opening = " ".join(first.text.split()[:20])
        if any(re.search(p, first.text.strip(), re.IGNORECASE) for p in self.sig.generic_openers):
            return 0.0, "a generic opening"
        specific = hits(opening, self.sig.value_words) + hits(opening, self.sig.visual_words) + hits(opening, self.sig.emotion_words) + (1 if "?" in opening else 0)
        personal = 1 if first.kind == "character" and hits(opening, self.sig.first_person) else 0
        score = min(1.0, 0.3 + 0.2 * min(specific, 3) + 0.15 * personal + (0.1 if first.hesitations else 0.0))
        return score, f"opens with {'a character' if first.kind == 'character' else 'the narrator'}; {specific} concrete signals in the first words"

    def character_contribution(self, c: Candidate) -> tuple[float, str]:
        values = [(self.meaningful(t), t) for t in c.characters]
        best = max(values, key=lambda v: v[0], default=(0.0, None))
        if best[0] == 0.0:
            return 0.0, "no first-person turn that carries an observation, a discovery or a feeling"
        extra = 0.05 * (sum(1 for v, _ in values if v > 0) - 1)
        return min(1.0, best[0] + extra), f"{sum(1 for v, _ in values if v > 0)} meaningful turn(s); the strongest is {best[1].id} ({best[1].speaker})"

    def narrative_engagement(self, c: Candidate) -> tuple[float, str]:
        kinds = [t.kind for t in c.turns]
        changes = sum(1 for a, b in zip(kinds, kinds[1:], strict=False) if a != b)
        score = min(1.0, 0.35 + 0.2 * changes)
        note = f"{changes} change(s) of speaker"
        run = self.cfg.score.mechanical_run
        if len(kinds) >= run and all(a != b for a, b in zip(kinds, kinds[1:], strict=False)):
            score -= 0.25
            note += "; strictly alternating"
        if max(t.seconds for t in c.turns) / c.seconds > self.cfg.score.max_single_turn_share:
            score -= 0.25
            note += "; one turn takes most of the time (a monologue or a summary)"
        last = c.turns[-1]
        if last.kind == "narrator" and hits(re.split(r"(?<=[.!?])\s+", last.text.strip())[-1], self.sig.handover_phrases):
            score -= 0.5
            note += "; ends on a handover to a person the Short does not play"
        return max(0.0, score), note

    def introduced(self, c: Candidate, turn: Turn) -> bool:
        role = self.timeline.role(turn.speaker)
        tokens = role.tokens if role else []
        before = [t for t in c.turns if t.id != turn.id and t.start < turn.start]
        spoken = [turn.text] + [t.text for t in before if t.kind == "narrator"]
        return any(hits(text, tokens) for text in spoken)

    def comprehensibility(self, c: Candidate) -> tuple[float, str]:
        people = list(dict.fromkeys(t.speaker for t in c.characters))
        known = [self.introduced(c, next(t for t in c.characters if t.speaker == p)) for p in people]
        base = sum(1.0 if k else 0.55 for k in known) / len(known) if known else 0.0
        dependent = sum(hits(t.text, self.sig.dependency_phrases) for t in c.turns)
        first_words = words(c.turns[0].text)[:1]
        pronoun = 1 if first_words and first_words[0] in {"she", "he", "they", "her", "his"} and c.turns[0].kind == "narrator" else 0
        score = max(0.0, base - 0.15 * min(dependent, 3) - 0.15 * pronoun)
        return score, f"{sum(known)} of {len(known)} speaking people named in the audio, the rest by on-screen label; {dependent} reference(s) to the film; opening pronoun: {bool(pronoun)}"

    def emotional_authenticity(self, c: Candidate) -> tuple[float, str]:
        best, note = 0.0, "no character turn"
        for t in c.characters:
            tone = 0.3 if t.tone and t.tone.lower() not in self.sig.neutral_tones else 0.0
            score = 0.3 + tone + 0.1 * min(t.hesitations, 3) + 0.1 * min(hits(t.text, self.sig.emotion_words), 2) - (0.2 if t.text.count("!") > 1 else 0.0)
            if score > best:
                best, note = score, f"{t.id}: tone '{t.tone}', {t.hesitations} natural hesitation(s)"
        return min(1.0, best), note

    def suspense(self, c: Candidate) -> tuple[float, str]:
        text = " ".join(t.text for t in c.turns)
        open_hits = hits(text, self.sig.open_words)
        return min(1.0, 0.25 + 0.12 * min(open_hits, 4) + (0.2 if "?" in text else 0.0)), f"{open_hits} open-ended word(s); question: {'?' in text}"

    def reliability(self, c: Candidate) -> tuple[float, str]:
        known = {r.role for r in self.timeline.cast}
        worst, note = 1.0, "every speaker is in the cast; no finding left open"
        for t in c.turns:
            score = self.cfg.source_types[t.source_type].reliability
            if t.speaker not in known:
                score, note = 0.0, f"{t.id}: a speaker that is not in the cast plan"
            if t.id in self.timeline.open_findings:
                score, note = min(score, 0.4), f"{t.id}: a finding of the story's inspection is still open"
            worst = min(worst, score)
        if worst < 1.0 and note.startswith("every"):
            note = "a documented statement told as a performed reading (disclosed), not an authentic recording"
        return worst, note

    def visual_potential(self, c: Candidate) -> tuple[float, str]:
        text = " ".join(t.text for t in c.turns)
        score = min(1.0, 0.3 + 0.12 * min(hits(text, self.sig.visual_words), 4) + 0.1 * len({t.speaker for t in c.characters}))
        if not self.timeline.visual_timeline:
            return min(score, self.cfg.score.visual_cap_without_timeline), "capped: the film's visual plan is not attached to this timeline"
        return score, "concrete places, objects and people to show"

    def full_film_pull(self, c: Candidate) -> tuple[float, str]:
        last = c.turns[-1].text
        spoiler = hits(" ".join(t.text for t in c.turns), self.sig.resolution_words)
        score = 0.35 + 0.15 * min(hits(last, self.sig.open_words), 3) + (0.2 if "?" in last else 0.0) - (0.4 if spoiler else 0.0)
        return max(0.0, min(1.0, score)), f"ends on {'an open question' if '?' in last else 'a statement'}; resolution words: {spoiler}"

    def score(self, c: Candidate) -> Candidate:
        parts = {"hook_strength": self.hook_strength, "character_contribution": self.character_contribution, "narrative_engagement": self.narrative_engagement,
                 "independent_comprehensibility": self.comprehensibility, "emotional_authenticity": self.emotional_authenticity, "suspense": self.suspense,
                 "factual_reliability": self.reliability, "visual_potential": self.visual_potential, "full_film_pull": self.full_film_pull}
        for name, fn in parts.items():
            c.scores[name], c.notes[name] = fn(c)
        c.scores["differentiation"], c.notes["differentiation"] = 1.0, "not yet compared with the other chosen Shorts"
        self.total(c)
        return c

    def total(self, c: Candidate) -> None:
        sc = self.cfg.score
        c.total = round(sum(sc.weights[k] * c.scores[k] for k in sc.weights), 4)
        c.rejected = [f"{k} {c.scores[k]:.2f} is below its floor {floor:.2f}" for k, floor in sc.floors.items() if c.scores[k] < floor]
        if c.scores["character_contribution"] == 0.0:
            c.rejected.insert(0, "hard rule: no meaningful first-person character contribution")
        if c.total < sc.min_total:
            c.rejected.append(f"total {c.total:.2f} is below {sc.min_total:.2f}")
