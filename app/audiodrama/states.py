"""The feeling of a person as a chain of states over the lines of a drama, not a tag per line. A state is four numbers: G grief, T tears, A arousal, V valence. The model fills for each character line the trigger, the
intent and the numbers it ends in (`out`); the program copies each line's `in` from the previous `out` of the same role, checks the chain against the rules of the config (`states`), and derives the delivery
(speed, tag, level) from the numbers, so that the tags are the same for a whole stretch of a state and a person never flips from tears to cheer between two lines."""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field

from app.audiodrama.settings import AudioDramaConfig


@dataclass(frozen=True)
class State:
    G: float = 0.0
    T: float = 0.0
    A: float = 0.2
    V: float = 0.5

    @classmethod
    def of(cls, data: dict) -> State:
        return cls(*(float(data[k]) for k in ("G", "T", "A", "V")))

    def as_dict(self) -> dict:
        return {"G": self.G, "T": self.T, "A": self.A, "V": self.V}


@dataclass
class StateRecord:
    line: str
    role: str
    phase: str                     # before_death | after_death
    layer: str                     # present | past
    out: State
    trigger: str = ""
    intent: str = ""
    seconds: float = 0.0           # the line's length (from its words), for the one-peak-per-40-s rule
    markers: list[str] = field(default_factory=list)       # the delivery and sound markers the line's text uses
    inner: list[str] = field(default_factory=list)         # the same without the first one (the program replaces the first marker by the state's delivery)
    grief_class: str = "none"
    in_: State = State()
    event: str = ""                # "shock" where the line is the person's first contact with something shocking


class StateChain:
    def __init__(self, cfg: AudioDramaConfig):
        self.cfg = cfg
        self.rules = cfg.states

    # -- the starting numbers of a role in a scene ------------------------------------------------------
    def seed(self, card_state: str, grief_class: str, phase: str) -> State:
        """The state a scene card's word means for a person of this grief class: grief at the class floor after the death, none before."""
        value = self.rules.card_values[card_state]
        floor = self.rules.grief_floor[grief_class] if phase == "after_death" else 0.0
        return State(G=floor, T=value.T, A=value.A, V=value.V)

    def link(self, records: list[StateRecord], seeds: dict[str, State]) -> None:
        """Every record's `in` is the previous `out` of its role (the seed for a role's first line): the model never writes `in`."""
        last = dict(seeds)
        for record in records:
            record.in_ = last.get(record.role, State())
            last[record.role] = record.out

    # -- the delivery a state is acted with -----------------------------------------------------------
    def class_of(self, state: State) -> str:
        for rule in self.rules.classes:
            if self._holds(rule.when, state):
                return rule.name
        raise ValueError("config states.classes has no rule that holds for every state (it needs a last rule with an empty condition)")

    def delivery_of(self, state: State) -> str:
        name = self.class_of(state)
        return next(r.delivery for r in self.rules.classes if r.name == name)

    @staticmethod
    def _holds(when: dict[str, float], state: State) -> bool:
        for key, bound in when.items():
            kind, side = key.rsplit("_", 1)[0], key.rsplit("_", 1)[1]
            value = getattr(state, kind)
            if (side == "min" and value < bound) or (side == "max" and value > bound):
                return False
        return True

    def speed_of(self, state: State, layer: str) -> float:
        speed = self.cfg.performance.deliveries[self.delivery_of(state)].speed
        return speed + (self.cfg.time_layers.past.tempo_delta if layer == "past" else 0.0)

    # -- the checks ------------------------------------------------------------------------------------
    def problems(self, records: list[StateRecord]) -> tuple[list[str], list[str]]:
        """(hard problems, warnings) of a chain of records in the order of the lines. Each names the line."""
        hard, warn = [], []
        s = self.rules.steps
        by_role: dict[str, list[StateRecord]] = {}
        for r in records:
            by_role.setdefault(r.role, []).append(r)
        for role, rows in by_role.items():
            for index, r in enumerate(rows):
                hard += self._line(r, rows[:index], role)
            hard += self._flips(rows)
            hard += self._shock(rows)
            hard += self._variety(role, rows)
            tempo_hard, tempo_warn = self._tempo(rows)
            hard += tempo_hard
            warn += tempo_warn
        warn += self._peaks(records, s)
        hard += self._grief_share(records)
        return hard, warn

    def _line(self, r: StateRecord, before: list[StateRecord], role: str) -> list[str]:
        s, found = self.rules.steps, []
        floor = self.rules.grief_floor[r.grief_class] if r.phase == "after_death" else 0.0
        if r.phase == "before_death" and r.out.G > 0:
            found.append(f"{r.line} {role}: grief {r.out.G:g} before the death (it is 0 until the person learns of it)")
        if floor > r.out.G:
            found.append(f"{r.line} {role}: grief {r.out.G:g} is under the floor {floor:g} of a {r.grief_class} after the death: grief stays to the end")
        if abs(r.out.G - r.in_.G) > s.dG and not r.trigger:
            found.append(f"{r.line} {role}: grief moves by {abs(r.out.G - r.in_.G):.2f} in one line without a trigger")
        limit = self.rules.shock.dA if r.event == "shock" else s.dA
        if abs(r.out.A - r.in_.A) > limit + 1e-9:
            found.append(f"{r.line} {role}: arousal moves by {abs(r.out.A - r.in_.A):.2f} in one line, at most {limit:g}")
        if abs(r.out.V - r.in_.V) > s.dV + 1e-9:
            found.append(f"{r.line} {role}: valence moves by {abs(r.out.V - r.in_.V):.2f} in one line, at most {s.dV:g}")
        up = r.out.T - r.in_.T
        if up > (s.dT_up_triggered if r.trigger else s.dT_up) + 1e-9:
            found.append(f"{r.line} {role}: tears rise by {up:.2f} in one line, at most {s.dT_up_triggered if r.trigger else s.dT_up:g}")
        if -up > s.dT_down + 1e-9:
            found.append(f"{r.line} {role}: tears fall by {-up:.2f} in one line, at most {s.dT_down:g}")
        if r.out.T >= s.cry_T > r.in_.T and not r.trigger:
            ramp = [p.out.T for p in before[-s.ramp_lines:]] if s.ramp_lines else []
            if len(ramp) < s.ramp_lines or any(b <= a or a < s.ramp_min_T for a, b in zip(ramp, ramp[1:], strict=False)) or (ramp and ramp[-1] < s.ramp_min_T):
                found.append(f"{r.line} {role}: crying starts without {s.ramp_lines} ramp lines of rising tears and without a trigger in the card")
        if any(s.cry_T <= p.out.T for p in before[-s.residue_lines:]) and s.residue_min_T > r.out.T:
            found.append(f"{r.line} {role}: tears fall under {s.residue_min_T:g} within {s.residue_lines} lines of crying")
        forbidden = self.rules.forbidden_when_grief
        if forbidden.threshold <= r.out.G:
            bad = [m for m in r.markers if m in forbidden.markers]
            if bad:
                found.append(f"{r.line} {role}: the marker {bad[0]} in a grieving person's line (grief {r.out.G:g}); the delivery comes from the state")
        return found

    def _shock(self, rows: list[StateRecord]) -> list[str]:
        """A line labelled shock leaves the person shaken (arousal up, valence down), and the professional mask returns by steps within the next lines."""
        rule, found = self.rules.shock, []
        for i, r in enumerate(rows):
            if r.event != "shock":
                continue
            if r.out.A < rule.min_A or r.out.V > rule.max_V:
                found.append(f"{r.line} {r.role}: a first contact with something shocking must leave the person shaken (arousal at least {rule.min_A:g}, valence at most {rule.max_V:g}), got A {r.out.A:g}, V {r.out.V:g}: a human reaction first, the professional mask later")
            after = rows[i + 1:i + 1 + rule.mask_lines]
            if len(after) == rule.mask_lines and not any(x.event == "shock" for x in after) and min(x.out.A for x in after) > r.out.A - rule.min_recovery:
                found.append(f"{r.line} {r.role}: the shock does not subside: arousal must fall by at least {rule.min_recovery:g} within {rule.mask_lines} lines (the professional mask returns line by line)")
        return found

    def _flips(self, rows: list[StateRecord]) -> list[str]:
        """No grief or crying delivery followed by a light one within `flip_lines` lines of the same person."""
        s, found = self.rules.steps, []
        heavy = set(self.rules.variety.heavy_classes)
        for i, r in enumerate(rows):
            if self.class_of(r.out) in heavy:
                for later in rows[i + 1:i + 1 + s.flip_lines]:
                    if self.delivery_of(later.out) in self.rules.flip_light:
                        found.append(f"{later.line} {r.role}: a light delivery within {s.flip_lines} lines of grief ({r.line}): a feeling does not flip")
                        break
        return found

    def _variety(self, role: str, rows: list[StateRecord]) -> list[str]:
        """Grief has an arc and more than one colour: no crying in the first lines of a scene (unless the person enters crying), no long run of one grief delivery, no same inner markers twice in a row,
        and at least `arc_min_classes` deliveries in a scene of a grieving person with `arc_min_lines` lines or more."""
        v, s, found = self.rules.variety, self.rules.steps, []
        if not rows:
            return found
        if s.cry_T > rows[0].in_.T:
            found += [f"{r.line} {role}: tears {r.out.T:.2f} in line {n} of the scene, at most {v.early_max_T:g} in the first {v.early_lines} lines: shock, denial, numbness or anger come before tears; tears come late" for n, r in enumerate(rows[:v.early_lines], 1) if v.early_max_T < r.out.T]
        classes = [self.class_of(r.out) for r in rows]
        run = 0
        for n, (r, name) in enumerate(zip(rows, classes, strict=True)):
            run = run + 1 if n and name == classes[n - 1] and name in v.heavy_classes else 1
            if run == v.max_same_delivery_run + 1:
                found.append(f"{r.line} {role}: the delivery {name} in more than {v.max_same_delivery_run} lines in a row: vary the colour (numbness, anger, a plain question, a small fond smile at a memory) while the grief stays underneath: change A, V and T by small steps")
        for n in range(1, len(rows)):
            a, b = rows[n - 1], rows[n]
            if a.inner and a.inner == b.inner and classes[n] in v.heavy_classes:
                found.append(f"{b.line} {role}: the same inner markers {a.inner} as the line before: do not repeat a tag combination in two lines in a row")
        if len(rows) >= v.arc_min_lines:
            sets = [tuple(r.inner) for r in rows]
            common = max(set(sets) - {()}, key=sets.count, default=())
            if common and sets.count(common) / len(rows) > v.max_same_inner_share:
                found.append(f"{rows[0].line} {role}: {sets.count(common)} of {len(rows)} lines carry the same markers {list(common)}: give the person more colour (different inner markers and deliveries by what each line means)")
        heavy = sum(1 for name in classes if name in v.heavy_classes)
        if len(rows) >= v.arc_min_lines and heavy * 2 >= len(rows) and len(set(classes)) < v.arc_min_classes:
            found.append(f"{rows[0].line} {role}: only {len(set(classes))} different deliveries in {len(rows)} lines, at least {v.arc_min_classes}: give the feeling an arc (shock or denial, anger, asking or bargaining, tears late)")
        return found

    def _tempo(self, rows: list[StateRecord]) -> tuple[list[str], list[str]]:
        hard, warn = [], []
        speeds = [self.speed_of(r.out, r.layer) for r in rows]
        for a, b, r in zip(speeds, speeds[1:], rows[1:], strict=False):
            if abs(b - a) > self.rules.tempo_step_fail:
                hard.append(f"{r.line} {r.role}: the tempo jumps by {abs(b - a):.2f} between two lines (fail above {self.rules.tempo_step_fail:g})")
            elif abs(b - a) > self.rules.tempo_step_warn:
                warn.append(f"{r.line} {r.role}: the tempo jumps by {abs(b - a):.2f} between two lines (warn above {self.rules.tempo_step_warn:g})")
        if len(speeds) > 3 and statistics.pstdev(speeds) < self.rules.tempo_sd_min:
            warn.append(f"{rows[0].role}: the tempo of the person hardly varies (sd {statistics.pstdev(speeds):.3f}, at least {self.rules.tempo_sd_min:g})")
        return hard, warn

    def _peaks(self, records: list[StateRecord], s) -> list[str]:
        found, clock, last = [], 0.0, None
        for r in records:
            if s.peak_T <= r.out.T or s.peak_A <= r.out.A:
                if last is not None and clock - last < s.peak_min_gap_s:
                    found.append(f"{r.line} {r.role}: a second emotional peak {clock - last:.0f} s after the last (at most one per {s.peak_min_gap_s:g} s)")
                last = clock
            clock += r.seconds
        return found

    def _grief_share(self, records: list[StateRecord]) -> list[str]:
        mine = [r for r in records if r.phase == "after_death" and r.layer == "present" and r.grief_class == "close_family"]
        if not mine:
            return []
        share = sum(1 for r in mine if self.rules.grief_share_G <= r.out.G) / len(mine)
        return [f"close family after the death: only {share:.0%} of the lines carry grief of {self.rules.grief_share_G:g}, at least {self.rules.grief_share_min:.0%}"] if share < self.rules.grief_share_min else []
