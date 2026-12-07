"""How the drama moves from one scene into the next, as numbers: the scene kit of a card (what its first seconds, its middle and its end are made of) and the transition recipes of the config
(`transitions`, `endings`, `entry`). The timeline reads these numbers; nothing here touches audio."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.audiodrama.cards import SceneCard, Walla
from app.audiodrama.models import Line, Script
from app.audiodrama.settings import AudioDramaConfig


@dataclass
class SpotCue:
    """One spot of a scene and the reason for it: the library sound, the line it belongs to, whether it comes `before`, `during` or `after` that line, and the words of the line (or of the card's movements,
    `source` "card") that give it its reason."""

    spot: str
    line_id: str
    when: str
    quote: str
    source: str = "line"
    prompt: str = ""               # a spot made on demand (not in the place's library): the sound prompt; `spot` is then its name

    @property
    def key(self) -> str:
        """The cue id of its sound file: a library spot of the place, or an on-demand sound by name."""
        return f"spot:custom:{self.spot}" if self.prompt else ""


@dataclass
class SceneKit:
    """What the Director's card asks of the sound of one scene: the library bed of its location, the spots a line gives a reason for (placed by `SpotPlanner`; the card's own suggestions are only suggestions),
    the background voices, the transition into it and the way it ends. `peak_line` is the line of the drama's one emotional peak when it is in this scene."""

    scene_id: str
    card_id: str
    location: str
    transition: str
    motif: str
    time_layer: str
    phase: str
    function: str
    ending_type: str
    act_end: bool
    bridge: bool
    spots: list[SpotCue] = field(default_factory=list)
    suggested: list[str] = field(default_factory=list)
    movements: list[str] = field(default_factory=list)
    walla: list[Walla] = field(default_factory=list)
    walla_reason: str = ""
    peak_line: str = ""

    @property
    def people_present(self) -> bool:
        """The card says people are about in the place (it has background lines): only then a murmur lies under the scene."""
        return bool(self.walla)


def kits_from_cards(cards: list[SceneCard]) -> dict[str, SceneKit]:
    """The kit of every card, keyed by the scene id of the screenplay built from the cards in order (`S1`, `S2`, ...)."""
    kits = {}
    for index, card in enumerate(cards):
        act_end = index + 1 == len(cards) or cards[index + 1].act != card.act
        kits[f"S{index + 1}"] = SceneKit(scene_id=f"S{index + 1}", card_id=card.id, location=card.location, transition=card.transition_in, motif=card.motif, time_layer=card.time_layer, phase=card.phase, function=card.function,
                                         ending_type=card.ending_type, act_end=act_end, bridge=card.is_bridge, suggested=list(card.spots), movements=list(card.movements), walla=list(card.entry_walla), walla_reason=card.entry_walla_reason)
    return kits


class TransitionPlanner:
    def __init__(self, cfg: AudioDramaConfig):
        self.cfg = cfg

    def gap_after(self, previous: SceneKit, kit: SceneKit) -> tuple[float, float, float]:
        """(the previous scene's tail until its bed has faded away: its ending's tail, the transition's tail and fade; the silence; their sum) between the last voice of `previous` and the scene `kit`'s start."""
        recipe = self.cfg.transitions[kit.transition]
        ending = self.cfg.endings[previous.ending_type].tail_s
        tail = ending + recipe.tail_s + recipe.fade_s
        return tail, recipe.silence_s, tail + recipe.silence_s

    def lead(self, kit: SceneKit, first: bool) -> float:
        """From the scene's start to its first voice: the bed (and the spot and background voices) first; after a sting the pause; the theme before the first scene."""
        if first:
            return self.cfg.entry.theme_voice_delay_s
        recipe = self.cfg.transitions[kit.transition]
        return recipe.bed_lead_s + (recipe.first_voice_delay_s if recipe.sting or recipe.signature else 0.0)


def assign_peak(kits: dict[str, SceneKit], script: Script, records: list[dict], cfg: AudioDramaConfig) -> str:
    """The drama's emotional peak: the line of the state chain with the highest tears plus grief, if it reaches the config's `peak_min`; its scene's kit gets the line's id. Returns the line id ('' when there is none)."""
    music = cfg.staging.music
    if not music.peaks or not records:
        return ""
    best = max(records, key=lambda r: r["out"]["T"] + r["out"]["G"])
    if best["out"]["T"] + best["out"]["G"] < music.peak_min:
        return ""
    for scene in script.scenes:
        if any(isinstance(i, Line) and i.id == best["line"] for i in scene.items) and not kits[scene.id].bridge:
            kits[scene.id].peak_line = best["line"]
            return best["line"]
    return ""
