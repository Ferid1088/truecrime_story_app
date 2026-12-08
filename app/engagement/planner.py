"""Where the subscribe call-to-actions go in a film.

The input is the story's own map: the editorial blueprint's beats (purpose, emotional load, mystery intensity, the questions a beat opens
and answers, the pause after it: all judged by the blueprint model when the story was analysed, so no new model call is made here) and
the audio plan's cues. A call-to-action sits only on the line between two beats, never inside one. Each slot looks in its window (a share
of the film's length, config `engagement.slots`), refuses every line that fails a rule (a tension peak, a cliffhanger, the build-up to a
reveal, an emotional scene, a time jump, a deliberate pause) and takes the best-scoring line left: a natural transition (a transition beat,
a chapter break, the end of an act) after a calm beat, near the centre of the window. A slot with no allowed line widens its window a few
steps; if still none, it is left out and the plan says why. It is never forced.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.engagement.settings import EngagementConfig, Slot

LEVELS = {"low": 0, "medium": 1, "high": 2}


@dataclass
class Beat:
    beat_id: str
    act_id: str
    words: int
    purpose: str
    emotional_load: str
    mystery_intensity: str
    pause_after: str
    opens: list[str]
    answers: list[str]
    unresolved: list[str]
    summary: str = ""
    cue_after: str | None = None
    start: float = 0.0
    end: float = 0.0


@dataclass
class Moment:
    slot: str
    kind: str
    time: float
    after_beat: str | None
    seconds: float
    score: float
    why: list[str]


@dataclass
class Plan:
    film_seconds: float
    moments: list[Moment] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    refused: list[dict] = field(default_factory=list)


def beats_from_blueprint(blueprint: dict, words_per_minute: float, cues: dict[str, str] | None = None,
                         pauses_seconds: dict[str, float] | None = None, timeline: dict[str, tuple[float, float]] | None = None) -> list[Beat]:
    """The story map. Times come from the rendered narration (`timeline`: beat id -> start, end) when it exists, else from the words."""
    cues, pauses, beats, clock = cues or {}, pauses_seconds or {}, [], 0.0
    for raw in blueprint["beats"]:
        beat = Beat(beat_id=raw["id"], act_id=str(raw.get("act_id") or ""), words=int(raw.get("words") or 0), purpose=raw.get("purpose") or "",
                    emotional_load=raw.get("emotional_load") or "medium", mystery_intensity=raw.get("mystery_intensity") or "medium",
                    pause_after=raw.get("pause_after") or "none", opens=list(raw.get("opens") or []), answers=list(raw.get("answers") or []),
                    unresolved=list(raw.get("unresolved") or []), summary=raw.get("summary") or "", cue_after=cues.get(raw["id"]))
        if timeline and beat.beat_id in timeline:
            beat.start, beat.end = timeline[beat.beat_id]
        else:
            beat.start = clock
            beat.end = clock + beat.words / words_per_minute * 60.0
        clock = beat.end + pauses.get(beat.beat_id, 0.0)
        beats.append(beat)
    return beats


class EngagementPlanner:
    def __init__(self, cfg: EngagementConfig):
        self.cfg = cfg
        self.rules = cfg.rules

    def refusal(self, before: Beat, after: Beat | None, kind: str) -> str | None:
        """Why a call-to-action of this kind may not go between these two beats (None: it may)."""
        r = self.rules
        if before.purpose in r.refuse_before_purposes:
            return f"the beat before is a {before.purpose} beat"
        if after is not None and after.purpose in r.refuse_after_purposes:
            return f"the beat after is a {after.purpose} beat"
        if before.pause_after in r.refuse_pause_after:
            return f"the story holds a {before.pause_after} pause here on purpose"
        if r.refuse_high_mystery_before_open_loop and before.mystery_intensity == "high" and (before.opens or before.unresolved):
            return "a cliffhanger: the beat before is at high mystery and leaves a question open"
        if kind == "spoken" and r.refuse_high_emotion_for_spoken and before.emotional_load == "high":
            return "the beat before is an emotional scene"
        if kind == "visual" and r.visual_refuse_high_emotion_and_high_mystery and before.emotional_load == "high" and before.mystery_intensity == "high":
            return "the beat before is a tension peak"
        return None

    def score(self, before: Beat, after: Beat | None, centre_closeness: float) -> tuple[float, list[str]]:
        s, r, why = 0.0, self.rules.score, []
        if before.purpose in self.rules.natural_purposes:
            s += r.natural_purpose
            why.append(f"a natural transition ({before.purpose})")
        if before.cue_after in self.rules.natural_cue_kinds:
            s += r.chapter_cue
            why.append("a chapter break in the audio plan")
        if after is not None and after.act_id != before.act_id:
            s += r.act_boundary
            why.append("an act boundary")
        for name, level, low, mid in (("emotion", before.emotional_load, r.low_emotion_before, r.medium_emotion_before),
                                      ("mystery", before.mystery_intensity, r.low_mystery_before, r.medium_mystery_before)):
            if LEVELS.get(level, 1) == 0:
                s += low
                why.append(f"low {name} before")
            elif LEVELS.get(level, 1) == 1:
                s += mid
        if before.answers:
            s += r.answers_a_question_before
            why.append("a question was just answered")
        if before.pause_after == "short":
            s += r.short_pause_before
        s += r.centre_of_window * centre_closeness
        return s, why

    def plan(self, beats: list[Beat], language: str) -> Plan:
        film = beats[-1].end
        out = Plan(film_seconds=film)
        if not self.cfg.enabled:
            out.warnings.append("engagement is switched off in the config")
            return out
        names = self.cfg.tier_for(film / 60.0).slots
        order = sorted((n for n in names if self.cfg.slots[n].kind != "closing"), key=lambda n: self.cfg.slots[n].kind != "spoken")
        taken: list[Moment] = []
        for name in order:
            moment = self._place(name, self.cfg.slots[name], beats, film, taken, out)
            if moment is not None:
                taken.append(moment)
        for name in names:
            if self.cfg.slots[name].kind == "closing":
                taken.append(Moment(name, "closing", film, beats[-1].beat_id, self.cfg.slots[name].seconds, 0.0, ["the end of the film"]))
        out.moments = sorted(taken, key=lambda m: m.time)
        return out

    def _place(self, name: str, slot: Slot, beats: list[Beat], film: float, taken: list[Moment], out: Plan) -> Moment | None:
        for step in range(self.cfg.widen_steps + 1):
            widen = step * self.cfg.widen_fraction_step
            lo, hi = max(0.0, slot.from_fraction - widen) * film, min(1.0, slot.to_fraction + widen) * film
            centre, half = (lo + hi) / 2, max((hi - lo) / 2, 1e-6)
            best: Moment | None = None
            for i, before in enumerate(beats[:-1]):
                after, t = beats[i + 1], before.end
                if not lo <= t <= hi:
                    continue
                if film - t < self.cfg.min_distance_from_end_seconds or any(abs(t - m.time) < self.cfg.min_gap_seconds for m in taken):
                    continue
                why_not = self.refusal(before, after, slot.kind)
                if why_not:
                    entry = {"slot": name, "after_beat": before.beat_id, "time": round(t, 1), "reason": why_not}
                    if entry not in out.refused:
                        out.refused.append(entry)
                    continue
                value, why = self.score(before, after, 1.0 - abs(t - centre) / half)
                if best is None or value > best.score:
                    best = Moment(name, slot.kind, t, before.beat_id, slot.seconds, round(value, 2), why or ["a calm line between two beats"])
            if best is not None:
                if step:
                    best.why.append(f"the window was widened {step} step(s)")
                return best
        out.warnings.append(f"slot {name}: no allowed line between beats in or near its window; it is left out, never forced")
        return None

    def check(self, plan: Plan, beats: list[Beat]) -> list[str]:
        """Every placed moment tested again against the rules (a plan edited by hand or an old plan on a changed story)."""
        by_end = {b.beat_id: i for i, b in enumerate(beats)}
        problems = []
        for m in plan.moments:
            if m.kind == "closing":
                continue
            i = by_end.get(m.after_beat or "")
            if i is None or i + 1 >= len(beats):
                problems.append(f"{m.slot}: no line after beat {m.after_beat}")
                continue
            why_not = self.refusal(beats[i], beats[i + 1], m.kind)
            if why_not:
                problems.append(f"{m.slot} after {m.after_beat}: {why_not}")
        return problems
