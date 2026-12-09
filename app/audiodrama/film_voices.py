"""The voices of the people in a film's first-person turns, made by the audio-drama stack (not by a premade voice with one plain style): the casting allocator casts every person by gender, age and kind
(a grieving relative gets a subdued voice), the stateful performer gives every turn its feeling (the person's state, the delivery it asks for, hesitations, fillers, breaths) from the person's kind, and the
take studio voices the segments (voice settings per delivery, the nonverbal sounds of the person, the language's tempo). The narrator's blocks never come here. Booked to the case like every drama call."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
from dataclasses import replace
from pathlib import Path

from app.agents.runner import run_agent
from app.audiodrama.cards import CardCharacter, CastPlan, CastRole, Introduction, SceneCard
from app.audiodrama.casting import Casting, CastingAllocator
from app.audiodrama.dialogue_craft import CraftChecker
from app.audiodrama.mixer import Mixer
from app.audiodrama.models import Line, Scene, Script, Take
from app.audiodrama.parser import ScriptParser
from app.audiodrama.performance import PerformanceError, parse_markup
from app.audiodrama.qa import QualityChecker
from app.audiodrama.settings import AudioDramaConfig
from app.audiodrama.state_performer import StatefulPerformer
from app.audiodrama.states import StateChain
from app.audiodrama.studio import TakeStudio
from app.core.ai_config import ai_config
from app.core.prompts import prompt
from app.providers.generation import get_generation_provider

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


def cast_film(roles: dict[str, dict], language: str, cfg: AudioDramaConfig | None = None, pool: list | None = None) -> Casting:
    """The people cast from the language's pool (or from `pool`: the voices that are still free when one person is cast again)."""
    cfg = cfg or ai_config.audiodrama_settings()
    return CastingAllocator(cfg, cfg.film_perspective.voice_tones, language not in cfg.film_perspective.premade_first_languages).allocate(cast_plan_of(roles, cfg), [], pool if pool is not None else cfg.pool(language))


def scaled_craft(cfg: AudioDramaConfig, words: int) -> AudioDramaConfig:
    """The config with the repeated-word limits of the craft rules grown for a turn of `words` words (they are made for a short line)."""
    craft, k = cfg.dialogue.craft, max(1, round(words / cfg.film_perspective.repeat_scale_words))
    return cfg.model_copy(update={"dialogue": cfg.dialogue.model_copy(update={"craft": craft.model_copy(update={"max_word_in_scene": craft.max_word_in_scene * k, "max_phrase_in_scene": craft.max_phrase_in_scene * k})})})


def windows_of(line: Line, size: int) -> list[Line]:
    """The turn cut in stretches of `size` words: a feeling word said again and again shows inside a stretch (the diversity of a long turn as a whole is naturally lower)."""
    words = line.text.split()
    return [Line(id=f"{line.id}.{k}", speaker=line.speaker, text=" ".join(words[k:k + size])) for k in range(0, max(len(words), 1), size) if len(words[k:k + size]) >= size // 2] or [line]


class FilmChain(StateChain):
    """The feeling chain of a film's turns. A turn is the first and only line of a person in its own scene: there is no line before it that the step limits (how far grief, arousal, valence and tears may move in one
    line) could be measured from, and the card's starting number is only a guess of how the person begins, a whole beat away from the last voice. The first line of a person is therefore measured against itself;
    every other check (the grief floor, the tears limit at a scene's start, the forbidden markers, variety, tempo) holds, and the steps hold between a person's own consecutive lines."""

    def _line(self, r, before, role):
        return super()._line(replace(r, in_=r.out) if not before else r, before, role)


class FilmPerformer(StatefulPerformer):
    """The stateful performer for a film's turns: no sound of `blocked_nonverbal` is offered, and the craft checks (a person who repeats herself, a turn of one feeling word, circular talk, months) are held on the
    performed words, so a finding makes the pass redo it with the finding told."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.chain = FilmChain(self.cfg)

    def tables(self, language: str) -> dict:
        tables = super().tables(language)
        tables["nonverbal"] = [n for n in tables["nonverbal"] if n not in self.cfg.film_perspective.blocked_nonverbal]
        return tables

    def extra_problems(self, script: Script, data) -> list[str]:
        return super().extra_problems(script, data) + self._craft_problems(script, data)

    def _craft_problems(self, script: Script, data) -> list[str]:
        problems: list[str] = []
        rows = {str(x.get("id")): x for scene in (data.get("scenes") if isinstance(data, dict) else None) or [] for x in scene.get("lines") or []}
        spoken = []
        for line in script.lines():
            text = str((rows.get(line.id) or {}).get("text") or line.text)
            try:
                plain = parse_markup(text, self.cfg)[0] if "<" in text else text
            except PerformanceError:
                continue                 # a marker the table does not know: the performer's own check reports it
            spoken.append(Line(id=line.id, speaker=line.speaker, text=plain))
        for line in spoken:          # each turn on its own: the limits of the craft rules are for one person's words in one scene, here every turn is a scene and a long one (grown with its length)
            checker = CraftChecker(scaled_craft(self.cfg, len(line.text.split())), script.language)
            for check in self.cfg.film_perspective.craft_checks:
                problems += getattr(checker, check)(windows_of(line, self.cfg.film_perspective.repeat_scale_words) if check == "grief_loops" else [line])
        return problems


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
            rows.append(f"{role}  {re.sub(r'[^A-Za-z0-9_.-]+', '_', spec['voice_name']).strip('_.-') or 'Voice'} {spec['voice_id']} {spec['gender']}, {spec['age']}, {rules.person_register}")
        parts, cards, seen = [], [], set()
        for number, b in enumerate(blocks, 1):
            spec = self.roles[b["speaker"]]
            state = rules.person_state[spec.get("filler_class", "witness")]
            cards.append(SceneCard(
                id=b["block_id"], act="", tier="B", function=spec.get("standing", ""), location="", time_layer="present", phase="after_death", characters=[CardCharacter(
                    role=b["speaker"], first_appearance=b["speaker"] not in seen, entry_state=state.state, peak=state.state, exit_state=state.state, trigger=spec.get("who", ""), grief_class=state.grief_class,
                    register=rules.person_register, relationship={})], anchors=[], words_target=len(b["text"].split()), ending_type="", transition_in="", motif="", action=spec.get("who", "")))
            seen.add(b["speaker"])
            parts.append(f"Scene {number} — {b['block_id']}\n(space: none)\n{b['speaker']}  «{state.state}»\n  {' '.join(b['text'].split())}\n")
        return "Film turns\nCast\n" + "\n".join(rows) + "\n\n" + "\n".join(parts), cards

    def _cache(self, blocks: list[dict]) -> Path:
        key = hashlib.sha256(json.dumps([[b["block_id"], b["text"], b["speaker"], {k: v for k, v in self.roles[b["speaker"]].items() if not k.startswith("voice_") and k != "honorific"}] for b in blocks] + [self.cfg.film_perspective.model_dump(include={"blocked_nonverbal", "craft_checks", "person_state", "person_register"})], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:20]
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
            performer = FilmPerformer(cards, cast, self.db, self.case_id)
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
    async def take(self, block: dict) -> tuple[Take, list[dict]]:
        """The block's take and what was checked: voiced, then the dry-take checks (lost words, pace) and the noise listener (a hiss) hold it; a take that fails is voiced again with another seed, at most
        `checks.max_fix_rounds` times, and the best of the takes is kept (fewest findings). The checks are returned with the take (the film's manifest keeps them)."""
        assert self.script is not None
        line = self.lines[block["block_id"]]
        character = self.script.characters[line.speaker]
        character.voice_id = self.roles[line.speaker]["voice_id"]
        character.gender = self.roles[line.speaker]["gender"]
        alone = Script(title="", characters=self.script.characters, scenes=[Scene(id=line.id, title="", items=[line])], language=self.language)
        quality = QualityChecker(Mixer(self.cfg.mix, self.cfg.seed, self.cfg.loudness), self.cfg)
        tries: list[tuple[int, Take, list[dict]]] = []
        unchecked: list[dict] = []
        credits, unpriced = 0, False
        for attempt in range(self.cfg.checks.max_fix_rounds + 1):
            take = await self.studio.take(character, line, self.language, attempt)
            credits, unpriced = credits + take.credits, unpriced or take.unpriced          # every attempt that was paid is paid, the one kept or not
            found = [{"check": f.kind, "message": f.message} for f in quality.takes(alone, {line.id: take})]
            heard = await self._hiss(take)
            if heard and "unavailable" in heard:
                unchecked.append(heard)
            elif heard:
                found.append(heard)
            tries.append((len(found), take, found))
            if not found:
                break
        _, best, report = min(tries, key=lambda t: t[0])
        return best, [{"attempts": len(tries), "findings": report, "unchecked": unchecked[-1:], "credits_paid": credits, "unpriced": unpriced}]

    async def _hiss(self, take: Take) -> dict | None:
        """The noise listener hears the turn alone: a hiss or a tape-like sound is a finding. The listener model is tried `listener_attempts` times (an empty provider answer is an error); when it stays unavailable the
        answer is `{"check": "hiss", "unavailable": ...}`: the turn is kept and the missing check is recorded openly, never silently and never fatal."""
        rules = self.cfg.film_perspective
        if not rules.listener_checks_enabled:
            return {"check": "hiss", "unavailable": "listener checks off by config (film_perspective.listener_checks_enabled)"}
        gen = get_generation_provider()
        data = "data:audio/mpeg;base64," + base64.b64encode(Path(take.path).read_bytes()).decode()
        for attempt in range(rules.listener_attempts):
            try:
                got, _ = await run_agent("audiodrama_noise_listener", gen, json.dumps({"variant": "a person's turn, voice only"}), system=prompt("audiodrama/noise_listener"), images=[data])
            except Exception as error:          # any failure of the listener route (an error, a timeout, an empty or broken answer) leaves the check unavailable, never the film dead
                if attempt + 1 == rules.listener_attempts:
                    return {"check": "hiss", "unavailable": f"the noise listener failed {rules.listener_attempts} times: {error}"}
                await asyncio.sleep(rules.listener_backoff_s[min(attempt, len(rules.listener_backoff_s) - 1)])
                continue
            if isinstance(got, dict) and (got.get("hiss") in rules.hiss_levels_retaken or got.get("tape_like")):
                return {"check": "hiss", "message": f"hiss {got.get('hiss')}, tape-like {got.get('tape_like')}: {got.get('note') or got.get('heard')}"}
            return None
        return None
