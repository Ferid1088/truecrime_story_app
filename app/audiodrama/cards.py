"""The plan of an audio drama as data: the cast plan (who the roles are and how each is introduced) and the scene cards (one card per scene: place, time, people, states, anchors, sound). The Director writes
them as JSON; this module reads them strictly (a missing or unknown field is an error that goes back to the Director), the plan review checks them, the dialogue writer treats them as binding."""

from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field
from typing import Any

from app.audiodrama.settings import AudioDramaConfig


class CardError(ValueError):
    """The JSON is not a valid cast plan or scene card: the message lists every problem (the Director repairs them)."""


@dataclass
class Anchor:
    """A fact the scene plays. `refs` are sentence ids of the English final (or paragraph numbers of an approved source), `keywords` the words of the drama's language that must be spoken when it is played."""

    id: str
    claim: str
    cls: str
    refs: list[str]
    keywords: list[str]
    spoken_by: str
    callback: bool = False


@dataclass
class Introduction:
    """How a person first reaches the listener: `line` is the exact words of the drama's language, `tokens` the title or name inside it, `by` the role that says it (the person itself for M2)."""

    method: str
    line: str
    tokens: list[str]
    by: str


@dataclass
class CastRole:
    role: str
    function: str
    name_status: str
    kind: str
    first_scene: str
    introduction: Introduction
    reinforcements: list[str]
    gender: str
    age_band: str
    register: str
    age_words: str
    verbal_tic: str
    address_forms: dict[str, str]
    grief_class: str
    traits: dict[str, float]
    trait_demo: str = ""
    filler_class: str = ""
    name_from_act: str = ""


@dataclass
class CastPlan:
    roles: list[CastRole]
    warnings: list[str] = field(default_factory=list)
    withheld_forms: dict[str, list[str]] = field(default_factory=dict)      # a withheld name of the plan -> its spellings in the drama's language (the name scan reads them too)

    def role(self, name: str) -> CastRole:
        return next(r for r in self.roles if r.role == name)

    def names(self) -> set[str]:
        return {r.role for r in self.roles}

    def withheld(self, entries: list[dict]) -> list[dict]:
        """The plan's withheld names with the spellings this cast plan gives in the drama's language added to each name: a scan of the drama's text reads every form."""
        out = []
        for entry in entries:
            forms = self.withheld_forms.get(str(entry.get("name")), [])
            out.append({**entry, "name": " ".join([str(entry.get("name") or ""), *forms])} if forms else entry)
        return out


@dataclass
class CardCharacter:
    """One speaking person in one scene: the arc of the feeling (entry, peak at the turning point, exit) on the config's ladder, and how the person stands to the others."""

    role: str
    first_appearance: bool
    entry_state: str
    peak: str
    exit_state: str
    trigger: str
    grief_class: str
    register: str
    relationship: dict[str, Any]
    overlay: list[str] = field(default_factory=list)


@dataclass
class Walla:
    """A background line by a voice that has no speaking part in the scene: it names the place by use and never carries a fact."""

    role: str
    text: str
    perspective: str


@dataclass
class TraitDemo:
    role: str
    trait: str
    description: str
    share_target: float


@dataclass
class SceneCard:
    id: str
    act: str
    tier: str
    function: str
    location: str
    time_layer: str
    phase: str
    characters: list[CardCharacter]
    anchors: list[Anchor]
    words_target: int
    ending_type: str
    transition_in: str
    motif: str
    listening_point: str = ""
    spots: list[str] = field(default_factory=list)
    recurring_sound: str = ""
    entry_walla: list[Walla] = field(default_factory=list)
    entry_walla_reason: str = ""
    place_anchor: str = ""
    place_words: list[str] = field(default_factory=list)
    trait_demo: TraitDemo | None = None
    want: str = ""
    obstacle: str = ""
    turning_point: str = ""
    state_change: str = ""
    withhold: list[str] = field(default_factory=list)
    since_last_scene: str = ""
    movements: list[str] = field(default_factory=list)
    time_gap: bool = False
    time_gap_days: int = 0
    date_said_aloud: str = ""
    narrator_line: str = ""
    merged: list[str] = field(default_factory=list)
    title: str = ""
    action: str = ""

    @property
    def speaking(self) -> list[str]:
        return [c.role for c in self.characters]

    @property
    def is_bridge(self) -> bool:
        return self.function == "bridge" or self.tier == "C"

    def seconds(self, words_per_second: float) -> float:
        """What the card runs, from its words (a bridge: the narrator's line)."""
        words = len(self.narrator_line.split()) if self.is_bridge else self.words_target
        return words / words_per_second

    def texts(self) -> list[str]:
        """Every string of the card that the listener could hear or that names a person (the withheld-name scan reads them all)."""
        out = [self.title, self.action, self.place_anchor, self.recurring_sound, self.listening_point, self.narrator_line, self.date_said_aloud, self.want, self.obstacle, self.turning_point, self.state_change, self.since_last_scene,
               self.motif, *self.spots, *self.place_words, *self.movements, *self.merged, *(w.text for w in self.entry_walla), *(w.role for w in self.entry_walla)]
        out += [a.claim for a in self.anchors] + [k for a in self.anchors for k in a.keywords]
        for c in self.characters:
            out += [c.role, c.trigger, c.register]
        if self.trait_demo:
            out += [self.trait_demo.description]
        return [t for t in out if t]

    def to_dict(self) -> dict:
        return asdict(self)


class _Reader:
    """Collects the problems of one JSON object while reading it."""

    def __init__(self, where: str, data: Any):
        self.where, self.problems = where, []
        self.data = data if isinstance(data, dict) else {}
        if not isinstance(data, dict):
            self.problems.append(f"{where}: not an object")

    def get(self, key: str, kind: type | tuple, default: Any = ...):
        if key not in self.data:
            if default is ...:
                self.problems.append(f"{self.where}: missing {key!r}")
                return None
            return default
        value = self.data[key]
        if isinstance(value, bool) and kind is not bool and bool not in (kind if isinstance(kind, tuple) else (kind,)):
            self.problems.append(f"{self.where}.{key}: a boolean where {kind} is needed")
        elif not isinstance(value, kind):
            self.problems.append(f"{self.where}.{key}: expected {kind}, got {type(value).__name__}")
            return default if default is not ... else None
        return value

    def one_of(self, key: str, allowed: list[str], default: Any = ...):
        value = self.get(key, str, default)
        if value is not None and value != default and value not in allowed:
            self.problems.append(f"{self.where}.{key}: {value!r} is not one of {allowed}")
        return value

    def strings(self, key: str, default: Any = ...) -> list[str]:
        value = self.get(key, list, default)
        if not value:
            return []
        if not all(isinstance(v, str) for v in value):
            self.problems.append(f"{self.where}.{key}: a list of strings is needed")
            return []
        return value

    def unknown(self, known: set[str]) -> None:
        extra = set(self.data) - known
        if extra:
            self.problems.append(f"{self.where}: unknown fields {sorted(extra)}")


def _introduction(data: Any, where: str, cfg: AudioDramaConfig) -> tuple[Introduction | None, list[str]]:
    r = _Reader(where, data)
    method = r.one_of("method", cfg.cards.intro_methods)
    line, by = r.get("line", str), r.get("by", str)
    tokens = r.strings("tokens")
    r.unknown({"method", "line", "tokens", "by"})
    if r.problems:
        return None, r.problems
    return Introduction(method=method, line=line, tokens=tokens, by=by), []


def cast_plan_from_dict(data: Any, cfg: AudioDramaConfig) -> CastPlan:
    """The cast plan of the Director's JSON; raises `CardError` with all problems."""
    top = _Reader("cast_plan", data)
    rows = top.get("roles", list)
    warnings = top.strings("warnings", [])
    forms = {str(k): [str(x) for x in v] for k, v in (top.get("withheld_forms", dict, {}) or {}).items() if isinstance(v, list)}
    roles, problems = [], []
    for index, row in enumerate(rows or []):
        r = _Reader(f"roles[{index}]", row)
        intro, bad = _introduction(r.data.get("introduction"), f"roles[{index}].introduction", cfg)
        r.problems += bad
        role = CastRole(
            role=r.get("role", str), function=r.get("function", str), name_status=r.one_of("name_status", cfg.cards.name_statuses), kind=r.one_of("kind", cfg.cards.kinds),
            first_scene=r.get("first_scene", str), introduction=intro, reinforcements=r.strings("reinforcements"), gender=r.one_of("gender", ["male", "female"]),
            age_band=r.one_of("age_band", cfg.casting.age_bands), register=r.get("register", str), age_words=r.get("age_words", str), verbal_tic=r.get("verbal_tic", str, ""),
            address_forms={k: str(v) for k, v in (r.get("address_forms", dict) or {}).items()}, grief_class=r.one_of("grief_class", cfg.cards.grief_classes),
            traits={k: float(v) for k, v in (r.get("traits", dict, {}) or {}).items()}, trait_demo=r.get("trait_demo", str, ""), filler_class=r.get("filler_class", str, ""),
            name_from_act=r.get("name_from_act", str, ""))
        r.unknown({"role", "function", "name_status", "name_from_act", "kind", "first_scene", "introduction", "reinforcements", "gender", "age_band", "register", "age_words", "verbal_tic", "address_forms",
                   "grief_class", "traits", "trait_demo", "filler_class"})
        problems += r.problems
        roles.append(role)
    if len({r.role for r in roles}) != len(roles):
        problems.append("cast_plan: a role is listed twice")
    top.unknown({"roles", "warnings", "withheld_forms"})
    problems = top.problems + problems
    if problems:
        raise CardError("; ".join(problems))
    return CastPlan(roles=roles, warnings=warnings, withheld_forms=forms)


def card_from_dict(data: Any, cfg: AudioDramaConfig) -> SceneCard:
    """One scene card of the Director's JSON; raises `CardError` with all problems."""
    r = _Reader(f"card {data.get('id') if isinstance(data, dict) else '?'}", data)
    c = cfg.cards
    characters = []
    for index, row in enumerate(r.get("characters", list, []) or []):
        k = _Reader(f"{r.where}.characters[{index}]", row)
        ladder = list(c.ladder)
        characters.append(CardCharacter(
            role=k.get("role", str), first_appearance=bool(k.get("first_appearance", bool)), entry_state=k.one_of("entry_state", ladder), peak=k.one_of("peak", ladder), exit_state=k.one_of("exit_state", ladder),
            trigger=k.get("trigger", str, ""), grief_class=k.one_of("grief_class", c.grief_classes), register=k.get("register", str), relationship=k.get("relationship", dict, {}) or {},
            overlay=k.strings("overlay", [])))
        k.unknown({"role", "first_appearance", "entry_state", "peak", "exit_state", "trigger", "grief_class", "register", "relationship", "overlay"})
        r.problems += k.problems
    anchors = []
    for index, row in enumerate(r.get("anchors", list, []) or []):
        k = _Reader(f"{r.where}.anchors[{index}]", row)
        anchors.append(Anchor(id=k.get("id", str), claim=k.get("claim", str), cls=k.one_of("cls", c.anchor_classes), refs=k.strings("refs"), keywords=k.strings("keywords"), spoken_by=k.get("spoken_by", str, ""),
                              callback=bool(k.get("callback", bool, False))))
        k.unknown({"id", "claim", "cls", "refs", "keywords", "spoken_by", "callback"})
        r.problems += k.problems
    walla = []
    for index, row in enumerate(r.get("entry_walla", list, []) or []):
        k = _Reader(f"{r.where}.entry_walla[{index}]", row)
        walla.append(Walla(role=k.get("role", str), text=k.get("text", str), perspective=k.one_of("perspective", list(cfg.space.perspectives))))
        k.unknown({"role", "text", "perspective"})
        r.problems += k.problems
    demo = None
    if r.data.get("trait_demo"):
        k = _Reader(f"{r.where}.trait_demo", r.data["trait_demo"])
        demo = TraitDemo(role=k.get("role", str), trait=k.get("trait", str), description=k.get("description", str), share_target=float(k.get("share_target", (int, float), 0.0)))
        k.unknown({"role", "trait", "description", "share_target"})
        r.problems += k.problems
    place = r.get("place_anchor", dict, {}) or {}
    pk = _Reader(f"{r.where}.place_anchor", place)
    place_text, place_words = pk.get("text", str, ""), pk.strings("words", [])
    pk.unknown({"text", "words"})
    r.problems += pk.problems
    ambience = _Reader(f"{r.where}.ambience", r.get("ambience", dict, {}) or {})
    spots, recurring = ambience.strings("spots", []), ambience.get("recurring_sound", str, "")
    ambience.unknown({"spots", "recurring_sound"})
    r.problems += ambience.problems
    transition = _Reader(f"{r.where}.transition_in", r.get("transition_in", dict))
    kind = transition.one_of("type", c.transition_types)
    motif = transition.get("motif", str, "")
    transition.unknown({"type", "motif"})
    r.problems += transition.problems
    card = SceneCard(
        id=r.get("id", str), act=r.get("act", str), tier=r.one_of("tier", c.tiers), function=r.one_of("function", c.functions), location=r.one_of("location", list(cfg.sound.locations), ""),
        time_layer=r.one_of("time_layer", c.time_layers), phase=r.one_of("phase", c.phases), characters=characters, anchors=anchors, words_target=int(r.get("words_target", (int, float), 0)),
        ending_type=r.one_of("ending_type", c.ending_types), transition_in=kind, motif=motif, listening_point=r.get("listening_point", str, ""), spots=spots, recurring_sound=recurring, entry_walla=walla,
        entry_walla_reason=r.get("entry_walla_reason", str, ""), place_anchor=place_text, place_words=place_words, trait_demo=demo, want=r.get("want", str, ""), obstacle=r.get("obstacle", str, ""),
        turning_point=r.get("turning_point", str, ""), state_change=r.get("state_change", str, ""), withhold=r.strings("withhold", []), since_last_scene=r.get("since_last_scene", str, ""),
        movements=r.strings("movements", []), time_gap=bool(r.get("time_gap", bool, False)), time_gap_days=int(r.get("time_gap_days", (int, float), 0)), date_said_aloud=r.get("date_said_aloud", str, ""),
        narrator_line=r.get("narrator_line", str, ""), merged=r.strings("merged", []), title=r.get("title", str, ""), action=r.get("action", str, ""))
    r.unknown({"id", "act", "tier", "function", "location", "time_layer", "phase", "characters", "anchors", "words_target", "ending_type", "transition_in", "ambience", "entry_walla", "entry_walla_reason",
               "place_anchor", "listening_point", "trait_demo", "want", "obstacle", "turning_point", "state_change", "withhold", "since_last_scene", "movements", "time_gap", "time_gap_days",
               "date_said_aloud", "narrator_line", "merged", "title", "action"})
    if r.problems:
        raise CardError("; ".join(r.problems))
    return card


def cards_from_list(rows: Any, cfg: AudioDramaConfig) -> list[SceneCard]:
    """All cards of a list; the problems of every card are collected into one `CardError`."""
    if not isinstance(rows, list):
        raise CardError("scene_cards: a list of cards is needed")
    cards, problems = [], []
    for row in rows:
        try:
            cards.append(card_from_dict(row, cfg))
        except CardError as e:
            problems.append(str(e))
    if problems:
        raise CardError(" | ".join(problems))
    return cards


def first_cards(cards: list[SceneCard], minutes: float | None, words_per_second: float) -> list[SceneCard]:
    """The first whole cards whose runtime is nearest to `minutes` (all cards without)."""
    if not minutes:
        return cards
    target, total, best, best_gap = minutes * 60, 0.0, 1, float("inf")
    for count, card in enumerate(cards, 1):
        total += card.seconds(words_per_second)
        if abs(total - target) < best_gap:
            best, best_gap = count, abs(total - target)
        if total > target:
            break
    return cards[:best]


def merge_raw_cards(first: dict, second: dict) -> dict:
    """The raw JSON of two adjacent cards of the same place, time layer and people as one card (the tier B merge): the first card's place, arrival and walla; every person with the first card's entry and the second
    card's peak and exit; every anchor of both; the words added; the second card's turning point and ending; the absorbed beat noted in "merged"."""
    out = copy.deepcopy(first)
    later = {c["role"]: c for c in second.get("characters", [])}
    for person in out.get("characters", []):
        if person["role"] in later:
            person["peak"], person["exit_state"] = later[person["role"]]["peak"], later[person["role"]]["exit_state"]
    out["characters"] += [copy.deepcopy(c) for c in second.get("characters", []) if c["role"] not in {p["role"] for p in out.get("characters", [])}]
    out["anchors"] = out.get("anchors", []) + copy.deepcopy(second.get("anchors", []))
    out["words_target"] = int(first.get("words_target", 0)) + int(second.get("words_target", 0))
    out["turning_point"], out["ending_type"] = second.get("turning_point", ""), second.get("ending_type", out.get("ending_type"))
    out["state_change"] = " ".join(x for x in (first.get("state_change", ""), second.get("state_change", "")) if x)
    out["withhold"] = sorted({*first.get("withhold", []), *second.get("withhold", [])})
    out["merged"] = [*first.get("merged", []), second.get("title") or second["id"], *second.get("merged", [])]
    out["trait_demo"] = first.get("trait_demo") or second.get("trait_demo")
    out["action"] = " ".join(x for x in (first.get("action", ""), second.get("action", "")) if x)
    return out
