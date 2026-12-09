"""Where the one subscribe call-to-action of a film goes.

The input is the story's own map: the editorial blueprint's beats (purpose, emotional load, mystery intensity, the questions a beat opens
and answers, the pause after it: all judged by the blueprint model when the story was analysed, so no new model call is made here) and
the audio plan's cues. The call-to-action sits only on the line between two beats, never inside one, in the config window (minutes 10 to 20).
Every line there that fails a rule (a tension peak, a cliffhanger, the build-up to a reveal, an emotional scene, a time jump, a deliberate pause)
is refused, and the best-scoring line left wins: a natural transition (a transition beat, a chapter break, the end of an act) after a calm beat,
near the centre of the window. With no allowed line the window widens a minute at a time inside its limits; if still none, the film gets no
call-to-action and the plan says why. It is never forced.
The call-to-action also keeps out of the logo sequence and of every detective board appearance (`busy`), so it never meets either.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.engagement.settings import EngagementConfig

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
    gap: float = 0.0          # the pause after the beat: the block begins this long after the beat's last word
    start: float = 0.0
    end: float = 0.0


@dataclass
class Moment:
    """The call-to-action block: it begins `start` seconds into the film, after beat `after_beat` (which ends at `time`) and its pause, and is `seconds` long."""
    time: float
    start: float
    after_beat: str
    seconds: float
    score: float
    why: list[str]


@dataclass
class Busy:
    """A stretch of the film the call-to-action keeps out of: the logo sequence with its music, a detective board appearance."""
    start: float
    end: float
    what: str


@dataclass
class Plan:
    film_seconds: float
    moment: Moment | None = None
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
                    unresolved=list(raw.get("unresolved") or []), summary=raw.get("summary") or "", cue_after=cues.get(raw["id"]),
                    gap=pauses.get(raw["id"], 0.0))
        if timeline and beat.beat_id in timeline:
            beat.start, beat.end = timeline[beat.beat_id]
        else:
            beat.start = clock
            beat.end = clock + beat.words / words_per_minute * 60.0
        clock = beat.end + pauses.get(beat.beat_id, 0.0)
        beats.append(beat)
    return beats


def busy_stretches(beats: list[Beat], board_cards: list[dict] | None, logo_end: float | None, min_gap_after_logo: float) -> list[Busy]:
    """The logo sequence (from the start to `logo_end` plus the board's gap after it) and the detective board appearances, scheduled exactly as the
    production script pins them."""
    from app.documentary.detective_board import board_schedule

    busy = [Busy(0.0, logo_end + min_gap_after_logo, "logo sequence")] if logo_end is not None else []
    spans = [{"beat_id": b.beat_id, "start": b.start, "end": b.end} for b in beats]
    return busy + [Busy(a["start"], a["end"], "detective board") for a in board_schedule(board_cards or [], spans, logo_end)]


class EngagementPlanner:
    def __init__(self, cfg: EngagementConfig):
        self.cfg = cfg
        self.rules = cfg.rules

    def refusal(self, before: Beat, after: Beat | None) -> str | None:
        """Why the call-to-action may not go between these two beats (None: it may)."""
        r = self.rules
        if before.purpose in r.refuse_before_purposes:
            return f"the beat before is a {before.purpose} beat"
        if after is not None and after.purpose in r.refuse_after_purposes:
            return f"the beat after is a {after.purpose} beat"
        if before.pause_after in r.refuse_pause_after:
            return f"the story holds a {before.pause_after} pause here on purpose"
        if r.refuse_high_mystery_before_open_loop and before.mystery_intensity == "high" and (before.opens or before.unresolved):
            return "a cliffhanger: the beat before is at high mystery and leaves a question open"
        if r.refuse_high_emotion and before.emotional_load == "high":
            return "the beat before is an emotional scene"
        if r.refuse_tension_peak and before.mystery_intensity == "high" and LEVELS.get(before.emotional_load, 1) >= 1:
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

    def plan(self, beats: list[Beat], language: str, block_seconds: float, busy: list[Busy] | None = None) -> Plan:
        film = beats[-1].end
        out = Plan(film_seconds=film)
        w = self.cfg.window
        if not self.cfg.enabled:
            out.warnings.append("engagement is switched off in the config")
        elif film / 60.0 < w.min_film_minutes:
            out.warnings.append(f"the film is {film / 60:.1f} min, shorter than {w.min_film_minutes:g} min: it gets no call-to-action")
        else:
            out.moment = self._place(beats, film, out, busy or [], block_seconds)
            if out.moment is None:
                out.warnings.append("no allowed line between beats in or near the window; the film gets no call-to-action, it is never forced")
        return out

    def _place(self, beats: list[Beat], film: float, out: Plan, busy: list[Busy], block_seconds: float) -> Moment | None:
        w = self.cfg.window
        floor, ceiling = w.widen_limits_minutes[0] * 60.0, min(w.widen_limits_minutes[1] * 60.0, film - self.cfg.min_distance_from_end_seconds)
        step, widen = max(w.widen_step_minutes * 60.0, 1.0), 0.0
        while True:
            lo = max(w.from_minutes * 60.0 - widen, floor)
            hi = min(w.to_minutes * 60.0 + widen, ceiling)
            centre, half = (lo + hi) / 2, max((hi - lo) / 2, 1e-6)
            best: Moment | None = None
            for i, before in enumerate(beats[:-1]):
                after, t = beats[i + 1], before.end
                start = t + before.gap
                if not (lo <= start and start + block_seconds <= hi):          # the whole block lies inside the window
                    continue
                why_not = self.refusal(before, after) or self.busy_with(start, block_seconds, busy)
                if why_not:
                    entry = {"after_beat": before.beat_id, "time": round(t, 1), "reason": why_not}
                    if entry not in out.refused:
                        out.refused.append(entry)
                    continue
                value, why = self.score(before, after, 1.0 - abs(start + block_seconds / 2 - centre) / half)
                if best is None or value > best.score:
                    best = Moment(t, round(start, 3), before.beat_id, block_seconds, round(value, 2), why or ["a calm line between two beats"])
            if best is not None:
                if widen:
                    best.why.append(f"the window was widened by {widen / 60:.0f} min")
                return best
            if lo <= floor and hi >= ceiling:
                return None
            widen += step

    @staticmethod
    def busy_with(start: float, seconds: float, busy: list[Busy]) -> str | None:
        return next((f"the {b.what} is on from {b.start:.0f}s to {b.end:.0f}s" for b in busy if start <= b.end and start + seconds >= b.start), None)

    def check(self, plan: Plan, beats: list[Beat], busy: list[Busy] | None = None) -> list[str]:
        """The placed moment tested again against the rules (a plan on a story that changed since)."""
        m = plan.moment
        if m is None:
            return []
        index = {b.beat_id: i for i, b in enumerate(beats)}.get(m.after_beat)
        if index is None or index + 1 >= len(beats):
            return [f"no line after beat {m.after_beat}"]
        why_not = self.refusal(beats[index], beats[index + 1]) or self.busy_with(m.start, m.seconds, busy or [])
        return [f"after {m.after_beat}: {why_not}"] if why_not else []
