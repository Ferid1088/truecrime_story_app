"""The spots of a scene (a door, a chair, a telephone) are placed only where a line or the card gives them a reason, never to fill a scene. The spot placer model reads the finished scenes and proposes
(spot, line, when, the words that give the reason); the code keeps a proposal only if the spot is in the place's library, the line is in the scene, the quoted words are in that line (or in the card's
movements), the spot is not used twice in the scene, not again in the next scene of the same place (unless the card's movements ask for it) and not beyond the maximum per scene. The kept plan is saved
with a hash of what went into it, so a re-mix places the same spots."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict
from pathlib import Path

from app.agents.runner import run_agent
from app.audiodrama.agents import Staged
from app.audiodrama.models import Line, Script
from app.audiodrama.transitions import SceneKit, SpotCue
from app.core.prompts import prompt, prompt_sha256

PUNCTUATION = re.compile(r"[\s‌‏‎.,;:!?؟،؛\"'«»()\[\]…—–-]+")


def plain(text: str) -> str:
    """The words of a text without marks and spacing, for finding a quote in a line."""
    return PUNCTUATION.sub(" ", text).strip().lower()


class SpotRulesChecker:
    """The rules of the config's `staging.spots`, applied to the placer's proposals scene by scene."""

    def __init__(self, cfg):
        self.cfg, self.rules = cfg, cfg.staging.spots

    def keep(self, kits: dict[str, SceneKit], script: Script, proposals: list[dict]) -> tuple[dict[str, list[SpotCue]], list[dict]]:
        """(the kept cues by scene, the rejected proposals with their reason)."""
        lines = {scene.id: {i.id: i.text for i in scene.items if isinstance(i, Line)} for scene in script.scenes}
        kept: dict[str, list[SpotCue]] = {scene_id: [] for scene_id in kits}
        rejected: list[dict] = []
        previous: tuple[str, set[str]] | None = None             # (location, spot names) of the scene before
        for scene_id, kit in kits.items():
            if kit.bridge:
                continue
            used = previous[1] if previous and previous[0] == kit.location and not self.rules.repeat_in_next_scene_of_place else set()
            names: dict[str, int] = {}
            for row in (p for p in proposals if p.get("scene") == scene_id):
                cue, why = self._cue(kit, lines.get(scene_id, {}), row, names, used, len(kept[scene_id]))
                if cue is None:
                    rejected.append({**row, "rejected": why})
                    continue
                names[cue.spot] = names.get(cue.spot, 0) + 1
                kept[scene_id].append(cue)
            previous = (kit.location, {c.spot for c in kept[scene_id]})
        return kept, rejected

    def _cue(self, kit: SceneKit, lines: dict[str, str], row: dict, names: dict[str, int], used: set[str], count: int) -> tuple[SpotCue | None, str]:
        spot, line, when, quote = str(row.get("spot", "")), str(row.get("line", "")), str(row.get("when", "")), str(row.get("quote", ""))
        source = "card" if row.get("source") == "card" else "line"
        library = self.cfg.sound.locations.get(kit.location)
        made = row.get("new_sound")
        sound_prompt = ""
        if isinstance(made, dict):
            spot, sound_prompt = str(made.get("name", "")), str(made.get("prompt", "")).strip()
            if not self.rules.on_demand:
                return None, "sounds on demand are off"
            if not re.match(self.rules.on_demand_name_pattern, spot) or not sound_prompt or len(sound_prompt) > self.rules.on_demand_max_prompt_chars:
                return None, "the new sound needs a lower-case name and a short English prompt"
        elif library is None or spot not in library.spots:
            return None, "not a spot of the place's library"
        if when not in self.rules.whens:
            return None, f"when {when!r} is not one of {self.rules.whens}"
        if line not in lines:
            return None, "the line is not in the scene"
        if len(plain(quote)) < self.rules.min_quote_chars:
            return None, "no quoted words"
        if source == "card":
            if not any(plain(quote) in plain(m) for m in kit.movements):
                return None, "the quoted words are not in the card's movements"
        elif plain(quote) not in plain(lines[line]):
            return None, "the quoted words are not in the line"
        if count >= self.rules.max_per_scene:
            return None, "more spots than the scene may have"
        if names.get(spot, 0) >= self.rules.max_per_name_per_scene:
            return None, "the spot is already in the scene"
        if spot in used and source != "card":
            return None, "the same spot was in the scene before, in the same place, and the card does not ask for it again"
        return SpotCue(spot, line, when, quote, source, sound_prompt), ""


class SpotPlanner(Staged):
    cues: list[dict] = []          # the owner-proxy critic's sound cues (action, entity, the sound to make): a hint for the placer, never a command

    def payload(self, kits: dict[str, SceneKit], script: Script) -> dict:
        scenes = []
        for scene in script.scenes:
            kit = kits[scene.id]
            if kit.bridge:
                continue
            library = self.cfg.sound.locations[kit.location].spots
            scenes.append({"scene": scene.id, "location": kit.location, "spots_of_the_place": library, "suggested_by_the_director": kit.suggested, "movements": kit.movements,
                           "cues_noted_by_the_critic": [c for c in self.cues if c.get("scene") == kit.card_id],
                           "lines": [{"id": i.id, "speaker": script.characters[i.speaker].key, "words": i.text} for i in scene.items if isinstance(i, Line)]})
        return {"max_spots_per_scene": self.cfg.staging.spots.max_per_scene, "sounds_on_demand": self.cfg.staging.spots.on_demand, "scenes": scenes}

    async def plan(self, kits: dict[str, SceneKit], script: Script, save_as: Path) -> list[dict]:
        """The spots of every scene put into the kits (`kit.spots`); returns the rejected proposals. Saved in `save_as` with the hash of the payload, the prompt and the rules."""
        payload = self.payload(kits, script)
        body = json.dumps(payload, ensure_ascii=False)
        key = hashlib.sha256((body + prompt_sha256("audiodrama/spot_placer") + self.cfg.staging.model_dump_json()).encode()).hexdigest()
        saved = json.loads(save_as.read_text(encoding="utf-8")) if save_as.exists() else {}
        if saved.get("key") != key:
            data, _ = await self._run("Drama spot placer", lambda: run_agent("audiodrama_spot_placer", self.gen, body, system=prompt("audiodrama/spot_placer")), "interaction_director")
            proposals = [p for p in (data.get("spots") if isinstance(data, dict) else None) or [] if isinstance(p, dict)]
            saved = {"key": key, "proposals": proposals}
        kept, rejected = SpotRulesChecker(self.cfg).keep(kits, script, saved["proposals"])
        for scene_id, cues in kept.items():
            kits[scene_id].spots = cues
        saved.update(kept={k: [asdict(c) for c in v] for k, v in kept.items()}, rejected=rejected)
        save_as.write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
        return rejected
