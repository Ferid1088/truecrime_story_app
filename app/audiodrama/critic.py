"""The owner-proxy critic: a strong model reads the whole finished text (or the plan) like the owner, against the lessons register, before any voice is paid for. Its hard findings go through the repair loop
(`DialogueWriter.repair_reviewed`); its sound cues feed the spot placer. The lessons are in `config/parameters/owner_lessons.json`, the questions in `prompts/audiodrama/owner_critic.md`."""

from __future__ import annotations

import json

from app.agents.runner import run_agent
from app.audiodrama import lessons as register
from app.audiodrama.agents import Staged
from app.audiodrama.cards import CastPlan, SceneCard
from app.audiodrama.craft_profile import hints
from app.audiodrama.native_speech import native_speech
from app.core.prompts import prompt


class OwnerProxyCritic(Staged):
    mode = ""                       # "multiperspective": the inspector's questions of the story mode are asked too
    sound_cues: list[dict] = []
    scene_notes: list[dict] = []

    def lessons_payload(self) -> list[dict]:
        return [{"id": x.id, "rule": x.rule, "question": x.ref if x.kind == "critic" else "", "bad": x.bad, "good": x.good} for x in register.load() if x.kind == "critic"]

    def payload(self, stage: str, language: str, cards: list[SceneCard], cast: CastPlan, scenes: list[dict]) -> dict:
        craft = self.cfg.dialogue.craft
        return {"stage": stage, "mode": self.mode, "language": language, "lessons": self.lessons_payload(), "craft_hints": hints(language),
                "native_speech": native_speech(language).prompt_block(craft.native_prompt_patterns, craft.native_prompt_calques),
                "cast": [{"role": r.role, "function": r.function, "gender": r.gender, "age_band": r.age_band, "register": r.register, "address_forms": r.address_forms, "grief_class": r.grief_class} for r in cast.roles],
                "scenes": scenes}

    async def _ask(self, stage: str, language: str, cards: list[SceneCard], cast: CastPlan, scenes: list[dict]) -> list[dict]:
        user = json.dumps(self.payload(stage, language, cards, cast, scenes), ensure_ascii=False)
        data, _ = await self._run(f"Drama owner critic ({stage})", lambda: run_agent("audiodrama_owner_critic", self.gen, user, system=prompt("audiodrama/owner_critic"),
                                                                                      cache_key=f"audiodrama{self.case_id or ''}:critic:{stage}:{language}"), "owner_critic")
        if not isinstance(data, dict):
            return []
        self.scene_notes = list(data.get("scenes") or [])
        self.sound_cues = [c for c in data.get("sound_cues") or [] if isinstance(c, dict)]
        known = {x.id for x in register.load()}
        return [f for f in data.get("findings") or [] if isinstance(f, dict) and f.get("lesson") in known]

    async def review(self, script, cards: list[SceneCard], cast: CastPlan, language: str) -> list[dict]:
        """The findings about the finished text (every card with its lines and its jump line)."""
        scenes = [{"card": c.id, "function": c.function, "time_layer": c.time_layer, "phase": c.phase, "transition_in": c.transition_in, "narrator_line": c.narrator_line, "location": c.location,
                   "want": c.want, "turning_point": c.turning_point,
                   "people": [{"role": p.role, "entry": p.entry_state, "peak": p.peak, "exit": p.exit_state, "register": p.register, "relationship": p.relationship} for p in c.characters],
                   "lines": [{"id": i.id, "role": i.speaker, "text": i.text} for i in s.items if hasattr(i, "speaker")]} for s, c in zip(script.scenes, cards, strict=True)]
        return await self._ask("text", language, cards, cast, scenes)

    async def review_plan(self, cards: list[SceneCard], cast: CastPlan, language: str) -> list[dict]:
        """The findings about the plan (cards only: jump lines, scene sizes, introductions, feelings per card)."""
        scenes = [{"card": c.id, "function": c.function, "time_layer": c.time_layer, "phase": c.phase, "transition_in": c.transition_in, "narrator_line": c.narrator_line, "action": c.action, "want": c.want,
                   "obstacle": c.obstacle, "turning_point": c.turning_point, "words_target": c.words_target,
                   "people": [{"role": p.role, "first_appearance": p.first_appearance, "entry": p.entry_state, "peak": p.peak, "exit": p.exit_state, "relationship": p.relationship} for p in c.characters]} for c in cards]
        return await self._ask("plan", language, cards, cast, scenes)

    def top_hard(self, findings: list[dict]) -> list[dict]:
        """The `critic_max_per_round` hard findings that matter most (by the config's question rank, then the order given): fixing a few at a time converges, fixing all at once makes the writer lose others."""
        craft = self.cfg.dialogue.craft
        rank = {q: n for n, q in enumerate(craft.critic_question_rank)}
        hard = [f for f in findings if f.get("severity") == "hard"]
        return sorted(hard, key=lambda f: rank.get(str(f.get("question")), len(rank)))[:craft.critic_max_per_round]

    @staticmethod
    def hard(findings: list[dict]) -> dict[str, list[str]]:
        """The hard findings by card id, as messages for the writer's repair (the lesson id first)."""
        out: dict[str, list[str]] = {}
        for f in findings:
            if f.get("severity") == "hard":
                fix = f" Corrected line: {f['corrected']}" if f.get("corrected") else ""
                out.setdefault(str(f.get("scene")), []).append(f"owner critic [{f.get('lesson')}/{f.get('question')}] line {f.get('line') or '-'}: {f.get('message')}.{fix}")
        return out
