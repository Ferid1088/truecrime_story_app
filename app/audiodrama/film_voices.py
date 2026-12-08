"""The voices of the people in a film's first-person turns, made by the audio-drama stack (not by a premade voice with one plain style): the casting allocator casts every person by gender, age and kind
(a grieving relative gets a subdued voice), the stateful performer gives every turn its feeling (the person's state, the delivery it asks for, hesitations, fillers, breaths) from the person's kind, and the
take studio voices the segments (voice settings per delivery, the nonverbal sounds of the person, the language's tempo). The narrator's blocks never come here. Booked to the case like every drama call."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from app.audiodrama.cards import CardCharacter, CastPlan, CastRole, Introduction, SceneCard
from app.audiodrama.casting import Casting, CastingAllocator
from app.audiodrama.models import Line, Script, Take
from app.audiodrama.parser import ScriptParser
from app.audiodrama.settings import AudioDramaConfig
from app.audiodrama.state_performer import StatefulPerformer
from app.audiodrama.studio import TakeStudio
from app.core.ai_config import ai_config

_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


def cast_plan_of(roles: dict[str, dict], cfg: AudioDramaConfig) -> CastPlan:
    """The film's people as the casting allocator reads them: their gender and age band, their kind (`filler_class`) and how hesitant they are."""
    out = []
    for name, spec in roles.items():
        kind = spec.get("filler_class", "witness")
        state = cfg.film_perspective.person_state[kind]
        out.append(CastRole(role=name, function=spec.get("standing", ""), name_status="never", kind="major", first_scene="", introduction=Introduction("M1", "", [], "narrator"), reinforcements=[],
                            gender=spec["gender"], age_band=spec["age"], register=cfg.film_perspective.person_register, age_words="", verbal_tic="", address_forms={}, grief_class=state.grief_class,
                            traits={"hesitation_behavior": float(spec.get("hesitation", 0.3))}, filler_class=kind))
    return CastPlan(roles=out)


def cast_film(roles: dict[str, dict], language: str, cfg: AudioDramaConfig | None = None) -> Casting:
    cfg = cfg or ai_config.audiodrama_settings()
    return CastingAllocator(cfg, cfg.film_perspective.voice_tones).allocate(cast_plan_of(roles, cfg), [], cfg.pool(language))


class FilmVoices:
    """`voice(block)` -> the block's take (a dict the voice renderer's assembly reads), after `prepare(blocks)` has performed all of a film's turns in one pass."""

    def __init__(self, db, case_id: int, language: str, roles: dict[str, dict], work: Path, studio: TakeStudio | None = None):
        self.db, self.case_id, self.language, self.roles = db, case_id, language, roles
        self.cfg = ai_config.audiodrama_settings()
        self.work = work
        work.mkdir(parents=True, exist_ok=True)
        self.studio = studio or TakeStudio(work, cfg=self.cfg)
        self.lines: dict[str, Line] = {}
        self.script: Script | None = None
        self.records: list[dict] = []

    # -- the performance pass -------------------------------------------------------------------------------------------
    def _screenplay(self, blocks: list[dict]) -> tuple[str, list[SceneCard]]:
        rules = self.cfg.film_perspective
        used = list(dict.fromkeys(b["speaker"] for b in blocks))
        rows = [f"{self.cfg.narrator_names[0]}  Bill {self.cfg.narrator_voice_id} narrator, a storyteller talking to a friend"]
        for role in used:
            spec = self.roles[role]
            rows.append(f"{role}  {spec['voice_name']} {spec['voice_id']} {spec['gender']}, {spec['age']}, {rules.person_register}")
        parts, cards, seen = [], [], set()
        for number, b in enumerate(blocks, 1):
            spec = self.roles[b["speaker"]]
            state = rules.person_state[spec.get("filler_class", "witness")]
            cards.append(SceneCard(
                id=b["block_id"], act="", tier="B", function=spec.get("standing", ""), location="", time_layer="present", phase="after_death", characters=[CardCharacter(
                    role=b["speaker"], first_appearance=b["speaker"] not in seen, entry_state=state.state, peak=state.state, exit_state=state.state, trigger=spec.get("who", ""), grief_class=state.grief_class,
                    register=rules.person_register, relationship={})], anchors=[], words_target=len(b["text"].split()), ending_type="", transition_in="", motif="", action=spec.get("who", "")))
            seen.add(b["speaker"])
            parts.append(f"Scene {number} — {b['block_id']}\n(space: none)\n{b['speaker']}  «{state.state}»\n  {b['text'].strip()}\n")
        return "Film turns\nCast\n" + "\n".join(rows) + "\n\n" + "\n".join(parts), cards

    def _cache(self, blocks: list[dict]) -> Path:
        key = hashlib.sha256(json.dumps([[b["block_id"], b["text"], b["speaker"], self.roles[b["speaker"]]] for b in blocks], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:20]
        return self.work / f"performed_{key}.txt"

    async def prepare(self, blocks: list[dict]) -> None:
        turns = [b for b in blocks if b.get("speaker")]
        text, cards = self._screenplay(turns)
        parser = ScriptParser(self.cfg)
        cache = self._cache(turns)
        if cache.exists():
            performed = cache.read_text(encoding="utf-8")
        else:
            script = parser.parse(text, self.language)
            cast = cast_plan_of(self.roles, self.cfg)
            profiles = {r.role: dict(r.traits) for r in cast.roles}
            performer = StatefulPerformer(cards, cast, self.db, self.case_id)
            performer.mode = "multiperspective"
            performed, _ = await performer.perform(script, text, profiles)
            cache.write_text(performed, encoding="utf-8")
            self.records = performer.record_dump()
        self.script = parser.parse(performed, self.language)
        for block, line in zip(turns, self.script.lines(), strict=True):
            self.lines[block["block_id"]] = line
        for spec in self.roles.values():
            spec.setdefault("gender", "male")

    # -- the voices ------------------------------------------------------------------------------------------------------
    async def take(self, block: dict) -> Take:
        assert self.script is not None
        line = self.lines[block["block_id"]]
        character = self.script.characters[line.speaker]
        character.voice_id = self.roles[line.speaker]["voice_id"]
        character.gender = self.roles[line.speaker]["gender"]
        return await self.studio.take(character, line, self.language)
