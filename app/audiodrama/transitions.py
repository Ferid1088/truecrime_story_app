"""How the drama moves from one scene into the next, as numbers: the scene kit of a card (what its first seconds, its middle and its end are made of) and the transition recipes of the config
(`transitions`, `endings`, `entry`). The timeline reads these numbers; nothing here touches audio."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.audiodrama.cards import SceneCard, Walla
from app.audiodrama.settings import AudioDramaConfig


@dataclass
class SceneKit:
    """What the Director's card asks of the sound of one scene: the library bed of its location, its spots by name, the background voices, the transition into it and the way it ends."""

    scene_id: str
    card_id: str
    location: str
    transition: str
    motif: str
    time_layer: str
    phase: str
    ending_type: str
    act_end: bool
    bridge: bool
    spots: list[str] = field(default_factory=list)
    walla: list[Walla] = field(default_factory=list)
    walla_reason: str = ""

    @property
    def grief_underscore(self) -> bool:
        """After the death a present scene carries the grief underscore under the whole scene."""
        return not self.bridge and self.phase == "after_death" and self.time_layer == "present"


def kits_from_cards(cards: list[SceneCard]) -> dict[str, SceneKit]:
    """The kit of every card, keyed by the scene id of the screenplay built from the cards in order (`S1`, `S2`, ...)."""
    kits = {}
    for index, card in enumerate(cards):
        act_end = index + 1 == len(cards) or cards[index + 1].act != card.act
        kits[f"S{index + 1}"] = SceneKit(scene_id=f"S{index + 1}", card_id=card.id, location=card.location, transition=card.transition_in, motif=card.motif, time_layer=card.time_layer, phase=card.phase,
                                         ending_type=card.ending_type, act_end=act_end, bridge=card.is_bridge, spots=list(card.spots), walla=list(card.entry_walla), walla_reason=card.entry_walla_reason)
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
        return recipe.bed_lead_s + (recipe.first_voice_delay_s if recipe.sting else 0.0)
