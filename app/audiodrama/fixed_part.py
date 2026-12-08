"""The fixed part: one segment per language, made once and reused in every video (see `FixedPartSettings`). This module places it (the plan's choice of the best position, with its checks) and builds the screenplay of
a candidate version; the text itself is written by the drama writer from a brief (`prompts/audiodrama/fixed_part.md`) and kept in `config/parameters/fixed_part_<language>.json` once the owner approved a version."""

from __future__ import annotations

from app.audiodrama.cards import SceneCard
from app.audiodrama.settings import AudioDramaConfig


class PartPlacementError(ValueError):
    pass


class FixedPartPlacer:
    def __init__(self, cfg: AudioDramaConfig):
        self.cfg, self.rules = cfg, cfg.fixed_part

    def candidates(self, cards: list[SceneCard]) -> dict[str, int]:
        """The positions of the config as an index into `cards`: the part goes BEFORE the card at that index (len(cards) = at the end)."""
        found: dict[str, int] = {}
        if "after_hook" in self.rules.positions and len(cards) > 1:
            found["after_hook"] = 1
        if "before_act_2" in self.rules.positions:
            index = next((i for i, c in enumerate(cards) if c.act != cards[0].act), None)
            if index is not None:
                found["before_act_2"] = index
        return found

    def problem(self, cards: list[SceneCard], index: int) -> str:
        """Why the part may not stand before `cards[index]` (empty when it may): it must not cut a jump in time or break the pull of a cliff ending."""
        if not 0 < index <= len(cards):
            return "the part would open or fall outside the story"
        before, after = cards[index - 1], cards[index] if index < len(cards) else None
        if before.ending_type in self.rules.forbid_after_endings:
            return f"the card before ({before.id}) ends on a {before.ending_type} that leads into the next scene"
        if self.rules.forbid_inside_time_jump and (before.time_layer == "past" or (after is not None and after.transition_in in (self.cfg.cards.to_past, self.cfg.cards.to_present))):
            return "the part would stand inside a jump in time"
        return ""

    def place(self, cards: list[SceneCard]) -> tuple[str, int]:
        """(the position name, the index) of the first allowed position of the config's order that passes the checks; a `PartPlacementError` naming every refusal when none does."""
        refused = []
        for name in self.rules.positions:
            index = self.candidates(cards).get(name)
            if index is None:
                refused.append(f"{name}: no such place in this plan")
                continue
            why = self.problem(cards, index)
            if not why:
                return name, index
            refused.append(f"{name}: {why}")
        raise PartPlacementError("the fixed part has no allowed position: " + "; ".join(refused))
