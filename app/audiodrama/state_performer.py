"""The performance pass with the feeling chain: the model also returns for every character line the state it leaves the person in; the program links the states, checks the chain (`StateChain`), and writes
the delivery that the state asks for as the first marker of the line (and the quicker tempo of a scene of the past)."""

from __future__ import annotations

import re
from dataclasses import asdict
from typing import Any

from app.audiodrama.cards import CastPlan, SceneCard
from app.audiodrama.models import Line, Script
from app.audiodrama.performance import count_fillers, filler_target, markup_text, parse_markup
from app.audiodrama.performer import PerformanceDirector
from app.audiodrama.states import State, StateChain, StateRecord
from app.core.prompts import prompt

_FIRST_MARKER = re.compile(r"^\s*<[a-z_]+(?:\s+[a-z_]+=[0-9.]+)*\s*>\s*")
_MARKER_NAME = re.compile(r"<([a-z_]+)")


class StatefulPerformer(PerformanceDirector):
    """`cards[i]` is the card of `script.scenes[i]`."""

    def __init__(self, cards: list[SceneCard], cast: CastPlan, db=None, case_id: int | None = None, gen=None):
        super().__init__(db, case_id, gen)
        self.cards, self.cast = cards, cast
        self.chain = StateChain(self.cfg)
        self.records: list[StateRecord] = []
        self.profiles: dict[str, dict[str, float]] = {}
        self.mode = ""        # "multiperspective": a character recalls what happened (a first-person account is told afterwards), so no first-contact shock is demanded of its lines

    async def perform(self, script: Script, text: str, profiles: dict[str, dict[str, float]]) -> tuple[str, dict]:
        self.profiles = profiles
        return await super().perform(script, text, profiles)

    def prefix(self, language: str) -> str:
        return super().prefix(language) + "\n" + prompt("audiodrama/performance_state")

    # -- what the model is told ------------------------------------------------------------------------
    def _grief_class(self, card: SceneCard, role: str) -> str:
        person = next((c for c in card.characters if c.role == role), None)
        return person.grief_class if person else "none"

    def _seeds(self, card: SceneCard) -> dict[str, State]:
        return {c.role: self.chain.seed(c.entry_state, c.grief_class, card.phase) for c in card.characters}

    def extra_payload(self, script: Script) -> dict:
        scenes = []
        for scene, card in zip(script.scenes, self.cards, strict=True):
            scenes.append({"scene": scene.id, "card": card.id, "time_layer": card.time_layer, "phase": card.phase, "action": card.action, "turning_point": card.turning_point, "place": card.location,
                           "people": {c.role: {"grief_class": c.grief_class, "entry": c.entry_state, "peak": c.peak, "exit": c.exit_state, "trigger": c.trigger, "overlay": c.overlay,
                                               "start": self._seeds(card)[c.role].as_dict()} for c in card.characters}})
        return {"cards": scenes, "grief_floor": self.cfg.states.grief_floor}

    # -- the records -----------------------------------------------------------------------------------
    def _records(self, script: Script, rows: dict[str, dict]) -> tuple[list[list[StateRecord]], list[str]]:
        wps, per_scene, problems = self.cfg.drama.words_per_second, [], []
        for scene, card in zip(script.scenes, self.cards, strict=True):
            records = []
            for line in (i for i in scene.items if isinstance(i, Line) and not script.characters[i.speaker].is_narrator):
                row = rows.get(line.id) or {}
                state = row.get("state")
                try:
                    out = State.of(state["out"])
                    if not (0 <= out.G <= 1 and 0 <= out.T <= 1 and 0 <= out.A <= 1 and -1 <= out.V <= 1):
                        raise ValueError("out of range")
                except (KeyError, TypeError, ValueError):
                    problems.append(f"{line.id}: a character line needs state.out with G, T, A (0..1) and V (-1..1)")
                    continue
                records.append(StateRecord(line=line.id, role=line.speaker, phase=card.phase, layer=card.time_layer, out=out, trigger=str(state.get("trigger") or "").strip(),
                                           intent=str(state.get("intent") or ""), event="" if self.mode else str(state.get("event") or "").strip().lower(), seconds=len(line.text.split()) / wps, markers=_MARKER_NAME.findall(str(row.get("text") or "")),
                                           inner=_MARKER_NAME.findall(_FIRST_MARKER.sub("", str(row.get("text") or ""), count=1)),
                                           grief_class=self._grief_class(card, line.speaker)))
            self.chain.link(records, self._seeds(card))
            per_scene.append(records)
        return per_scene, problems

    def extra_problems(self, script: Script, data: Any) -> list[str]:
        rows = {str(line.get("id")): line for scene in (data.get("scenes") if isinstance(data, dict) else None) or [] for line in scene.get("lines") or []}
        per_scene, problems = self._records(script, rows)
        for records in per_scene:
            hard, _warn = self.chain.problems(records)
            problems += hard
        return problems + self._filler_problems(script, rows)

    def _filler_problems(self, script: Script, rows: dict[str, dict]) -> list[str]:
        """The fillers a person's traits ask for are in the words (at least `filler_floor_share` of the target over the whole piece); a person who grieves after the death is not asked (grief breaks sentences, it
        does not say fillers). The repair is a new answer of the model, not an insertion by the program."""
        craft, found = self.cfg.dialogue.craft, []
        exempt = {c.role for card in self.cards if card.phase == "after_death" for c in card.characters if c.grief_class in self.cfg.states.variety.no_filler_grief_classes}
        if not self.cfg.performance.fillers.get(script.language):
            return found
        for key, character in script.characters.items():
            mine = [i for i in script.lines() if i.speaker == key]
            words = sum(len(i.text.split()) for i in mine)
            professional = key in self.cast.names() and self.cfg.fillers_by_class.get(self.cast.role(key).filler_class, craft.filler_min_class_rate) < craft.filler_min_class_rate
            if character.is_narrator or key in exempt or professional or words < (self.cfg.perspective.filler_min_words if self.mode else craft.filler_min_words):
                continue
            target = filler_target(self.cfg.profile_of(self.profiles.get(key, {}) | character.profile), self.cfg)
            rate = sum(count_fillers(str(rows.get(i.id, {}).get("text") or ""), self.cfg, script.language) for i in mine) * 100 / words
            if rate < target * craft.filler_floor_share:
                found.append(f"{key}: {rate:.1f} fillers per 100 words, the traits ask for about {target:.1f}: at least {target * craft.filler_floor_share:.1f}; add the table's fillers, repeats and restarts where this person hesitates, searches for a word or is startled")
        return found

    # -- the delivery that the state asks for ------------------------------------------------------------
    def finish(self, script: Script, rows: dict[str, dict]) -> None:
        per_scene, _ = self._records(script, rows)
        self.records = [r for records in per_scene for r in records]
        for record in self.records:
            row = rows[record.line]
            body = _FIRST_MARKER.sub("", row["text"], count=1)
            row["text"] = f"<{self.chain.delivery_of(record.out)}>{body}"
            if record.layer == "past":
                row["text"] = self._quicker(row["text"])

    def _quicker(self, text: str) -> str:
        """Every speech segment of a line of the past a little faster (the config's `time_layers.past.tempo_delta`)."""
        perf, delta = self.cfg.performance, self.cfg.time_layers.past.tempo_delta
        _, segments = parse_markup(text, self.cfg)
        for seg in segments:
            if seg.kind == "speech":
                seg.speed = min(perf.speed_max, (seg.speed if seg.speed is not None else perf.deliveries[seg.delivery].speed) + delta)
        return markup_text(segments)

    def record_dump(self) -> list[dict]:
        return [{**asdict(r), "in_": r.in_.as_dict(), "out": r.out.as_dict()} for r in self.records]
