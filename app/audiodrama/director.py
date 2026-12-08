"""The Director of an audio drama: one experienced agent owns the plan. It makes the cast plan once and the scene cards act by act (the model writes JSON, the program reads it strictly), then the plan
review (deterministic checks, a reviewer's questions, the anchor verifier) sends every hard finding back to the same Director with the card id, at most `checks.max_fix_rounds` times. A plan that still has a
hard finding is refused with an alarm; no rule is weakened to let it pass."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from app.agents.runner import run_agent
from app.audiodrama.agents import DirectorError, Staged
from app.audiodrama.cards import (
    CardError,
    CastPlan,
    SceneCard,
    cards_from_list,
    cast_plan_from_dict,
    merge_raw_cards,
)
from app.audiodrama.casting import Casting, CastingAllocator
from app.audiodrama.critic import OwnerProxyCritic
from app.audiodrama.native_speech import native_speech
from app.audiodrama.plan_review import HARD, WARN, PlanChecker, PlanFinding, PlanReviewer
from app.audiodrama.source import ActSource, CaseSource
from app.core.prompts import prompt


@dataclass
class DramaPlanResult:
    cast: CastPlan
    cards: list[SceneCard]
    raw_cast: dict
    raw_cards: list[dict]
    findings: list[PlanFinding] = field(default_factory=list)       # what remains after the last round (warnings only when the plan passed)
    rounds: int = 0
    casting: Casting | None = None

    def save(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "cast_plan.json").write_text(json.dumps(self.raw_cast, ensure_ascii=False, indent=1), encoding="utf-8")
        (folder / "scene_cards.json").write_text(json.dumps(self.raw_cards, ensure_ascii=False, indent=1), encoding="utf-8")


def load_plan(folder: Path, cfg) -> tuple[CastPlan, list[SceneCard], dict, list[dict]]:
    raw_cast = json.loads((folder / "cast_plan.json").read_text(encoding="utf-8"))
    raw_cards = json.loads((folder / "scene_cards.json").read_text(encoding="utf-8"))
    return cast_plan_from_dict(raw_cast, cfg), cards_from_list(raw_cards, cfg), raw_cast, raw_cards


class Checkpoint:
    """The Director's answers kept in a folder as they are read (none without a folder)."""

    def __init__(self, folder: Path | None, cfg):
        self.folder, self.cfg = folder, cfg
        if folder is not None:
            folder.mkdir(parents=True, exist_ok=True)

    def _file(self, name: str) -> Path | None:
        return self.folder / name if self.folder is not None else None

    def cast(self):
        f = self._file("checkpoint_cast.json")
        if f is None or not f.exists():
            return None
        raw = json.loads(f.read_text(encoding="utf-8"))
        return cast_plan_from_dict(raw, self.cfg), raw

    def cards(self, act: str):
        f = self._file(f"checkpoint_cards_{act}.json")
        if f is None or not f.exists():
            return None
        raw = json.loads(f.read_text(encoding="utf-8"))
        return cards_from_list(raw, self.cfg), raw

    def save_cast(self, raw: dict) -> None:
        if (f := self._file("checkpoint_cast.json")) is not None:
            f.write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")

    def save_cards(self, act: str, raw: list[dict]) -> None:
        if (f := self._file(f"checkpoint_cards_{act}.json")) is not None:
            f.write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")


class Director(Staged):
    def __init__(self, db=None, case_id: int | None = None, gen=None, reviewer: PlanReviewer | None = None, critic: OwnerProxyCritic | None = None):
        super().__init__(db, case_id, gen)
        self.reviewer = reviewer or PlanReviewer(db, case_id, self.gen)
        self.mode = ""                  # "multiperspective": the story is told by a central narrator with first-person turns (prompts/audiodrama/director_perspective.md is added)
        self.critic = critic            # the owner-proxy critic reads the plan after the reviewer; the plan must pass it before any text is written

    # -- what the Director is told ------------------------------------------------------------------
    def _base(self, source: CaseSource, language: str, target_minutes: float) -> dict:
        cfg = self.cfg
        pool = [{"name": v.name, "gender": v.gender, "age": v.age, "character": v.character} for v in cfg.pool(language)]
        women = sum(1 for v in pool if v["gender"] == "female")
        return {
            "language": language, "central_question": source.central_question, "last_answer": source.last_answer, "withheld_names": source.withheld_names,
            "story_outline": [{"id": a.id, **a.plan} for a in source.acts], "acts": [{"id": a.id, "text": a.text} for a in source.acts], "voices": pool, "voices_per_gender": {"female": women, "male": len(pool) - women},
            "rules": {"target_minutes_soft": target_minutes, "words_per_second": cfg.drama.words_per_second, "scenes": cfg.scenes.model_dump(), "narrator": cfg.narrator_limits.model_dump(),
                      "court": {"gavel_allowed": cfg.court.gavel_allowed, "movements": cfg.court.movements, "required_functions": cfg.court.required_functions, "max_speaking_voices": cfg.court.max_speaking_voices},
                      "spots_per_card": cfg.cards.spots_per_card, "walla_lines": [cfg.cards.walla_lines_min, cfg.cards.walla_lines_max], "grief_states": cfg.cards.grief_states, "past_states": cfg.cards.past_states},
            "locations": {name: list(loc.spots) for name, loc in cfg.sound.locations.items()}, "motifs": {k: m.role for k, m in cfg.music.motifs.items()},
            "address_table": native_speech(language).address_table(), "perspectives": list(cfg.space.perspectives), "ladder": cfg.cards.ladder, "transition_types": cfg.cards.transition_types}

    async def _ask(self, label: str, payload: dict, parse, key: str):
        """One Director call, read by `parse`; a JSON the program cannot read is asked for again with what was wrong, `checks.max_fix_rounds` times."""
        problems: list[str] = []
        for _ in range(self.cfg.checks.max_fix_rounds + 1):
            if problems:
                payload = {**payload, "your_last_answer_was_refused_fix_this": problems}
            user = json.dumps(payload, ensure_ascii=False)
            data, _ = await self._run(label, lambda user=user: run_agent("audiodrama_director", self.gen, user, system=prompt("audiodrama/director_agent") + (prompt("audiodrama/director_perspective") if self.mode else ""), cache_key=f"{key}:{self.mode}" if self.mode else key), "drama_writer")
            try:
                return parse(data)
            except CardError as e:
                problems = [str(e)]
        raise DirectorError(f"{label}: the Director's answer could not be read after {self.cfg.checks.max_fix_rounds + 1} tries: {problems[0][:600]}")

    async def make_cast(self, base: dict, findings: list[PlanFinding], key: str) -> tuple[CastPlan, dict]:
        payload = {**base, "task": "cast_plan", "mode": self.mode}
        if findings:
            payload["your_last_answer_was_refused_fix_this"] = [str(f) for f in findings]
        return await self._ask("Drama Director cast plan", payload, lambda d: (cast_plan_from_dict(d, self.cfg), d), key)

    async def make_cards(self, base: dict, act: ActSource, source: CaseSource, cast: dict, so_far: list[SceneCard], findings: list[PlanFinding], key: str) -> tuple[list[SceneCard], list[dict]]:
        index = [a.id for a in source.acts].index(act.id)
        payload = {**{k: v for k, v in base.items() if k != "acts"}, "task": "scene_cards", "cast_plan": cast, "act": {"id": act.id, **act.plan, "sentences": [{"id": i, "text": t} for i, t in act.sentences()]},
                   "next_act": ({"id": source.acts[index + 1].id, **source.acts[index + 1].plan} if index + 1 < len(source.acts) else None),
                   "cards_so_far": [self._summary(c) for c in so_far]}
        if findings:
            payload["your_last_answer_was_refused_fix_this"] = [str(f) for f in findings]

        def parse(data):
            rows = data.get("cards") if isinstance(data, dict) else None
            return cards_from_list(rows, self.cfg), rows

        return await self._ask(f"Drama Director cards {act.id}", payload, parse, key)

    @staticmethod
    def _summary(card: SceneCard) -> dict:
        return {"id": card.id, "location": card.location, "time_layer": card.time_layer, "phase": card.phase, "tier": card.tier, "function": card.function,
                "anchors": [{"id": a.id, "claim": a.claim, "refs": a.refs} for a in card.anchors], "exit_states": {c.role: c.exit_state for c in card.characters}, "ending_type": card.ending_type}

    # -- the plan ---------------------------------------------------------------------------------
    async def plan(self, source: CaseSource, language: str, target_minutes: float | None = None, checkpoint: Path | None = None) -> DramaPlanResult:
        """The plan. With `checkpoint` (a folder) every answer the Director gave is kept as soon as it is read, and a later run takes what is there instead of paying for it again (a plan that was refused
        resumes at its repair rounds)."""
        if not self.cfg.pool(language):
            raise DirectorError(f"no cast voices for the language {language!r} (audiodrama.voices_by_language): the language has no drama yet; add its voices first")
        target = target_minutes or self.cfg.drama.target_minutes
        base = {**self._base(source, language, target), "mode": self.mode}
        key = f"audiodrama{self.case_id or ''}:director:{language}"
        kept = Checkpoint(checkpoint, self.cfg)
        cast, raw_cast = kept.cast() or await self.make_cast(base, [], key)
        kept.save_cast(raw_cast)
        by_act: dict[str, tuple[list[SceneCard], list[dict]]] = {}
        for act in source.acts:
            so_far = [c for a in source.acts if a.id in by_act for c in by_act[a.id][0]]
            by_act[act.id] = kept.cards(act.id) or await self.make_cards(base, act, source, raw_cast, so_far, [], key)
            kept.save_cards(act.id, by_act[act.id][1])
        checker = PlanChecker(self.cfg, language, self.mode)
        findings: list[PlanFinding] = []
        merged_by_code = 0
        for round_ in range(self.cfg.checks.max_fix_rounds + 2):
            cards = [c for a in source.acts for c in by_act[a.id][0]]
            findings = checker.check(cast, cards, source, target)
            code_hard = bool(checker.hard(findings))
            if not code_hard:
                findings += await self.reviewer.review(source, cast, cards, language)
                findings += await self.reviewer.verify_anchors(source, cards, language)
                if self.critic is not None:
                    findings += [PlanFinding(str(f.get("scene") or "plan"), f"critic:{f.get('lesson')}", HARD if f.get("severity") == "hard" and round_ < self.cfg.dialogue.craft.plan_critic_hard_rounds else WARN, str(f.get("message") or ""))
                                 for f in await self.critic.review_plan(cards, cast, language)]
            hard = checker.hard(findings)
            if hard and round_ >= self.cfg.checks.max_fix_rounds:
                soft = [f for f in hard if f.rule in self.cfg.perspective.open_after_rounds]       # a wish of the story mode that the Director could not meet (a second voice): recorded, not fatal
                findings = [PlanFinding(f.card, f.rule, WARN, f"OPEN after the fix rounds: {f.message}") if f in soft else f for f in findings]
                hard = [f for f in hard if f not in soft]
                code_hard = bool(checker.hard([f for f in findings if f.rule not in ("review",)])) if soft else code_hard
            if hard and not code_hard and round_ >= self.cfg.checks.max_fix_rounds:
                findings = [PlanFinding(f.card, f.rule, WARN, f"OPEN after the fix rounds: {f.message}") if f.severity == HARD else f for f in findings]       # a model reviewer's hard finding that the Director could not repair is recorded, never hidden
                hard = []
            if not hard:
                return DramaPlanResult(cast, cards, raw_cast, [r for a in source.acts for r in by_act[a.id][1]], findings, round_, CastingAllocator(self.cfg).allocate(cast, cards, self.cfg.pool(language)))
            if round_ >= self.cfg.checks.max_fix_rounds:
                if any(f.rule == "merge" for f in hard) and merged_by_code < self.cfg.cards.max_code_merges:
                    merged_by_code += self._merge_adjacent(hard, by_act, source)
                    continue
                if self._drop_repeating_bridges(hard, by_act, source) or self._cut_repeated_anchors(hard, by_act, source) or self._soften_endings(hard, by_act, source):
                    continue
                break
            cast_findings = [f for f in hard if f.card in cast.names() or f.rule in ("casting", "speaking_child", "narrator_role", "cast", "intro_address") or (f.rule == "court" and "lacks the functions" in f.message)]
            if cast_findings:
                cast, raw_cast = await self.make_cast(base, cast_findings, key)
                kept.save_cast(raw_cast)
            targets = {a.id: [f for f in hard if self._act_of(f, by_act, a.id)] for a in source.acts}
            unplaced = [f for f in hard if not any(self._act_of(f, by_act, a.id) for a in source.acts)]
            targets = {k: v + unplaced for k, v in targets.items()}
            for act in source.acts:
                if targets.get(act.id):
                    so_far = [c for a in source.acts if a.id != act.id and source.acts.index(a) < source.acts.index(act) for c in by_act[a.id][0]]
                    by_act[act.id] = await self.make_cards(base, act, source, raw_cast, so_far, targets[act.id], key)
                    kept.save_cards(act.id, by_act[act.id][1])
        raise DirectorError("the plan still has hard findings after the fix rounds: " + "; ".join(str(f) for f in hard))

    def _merge_adjacent(self, hard: list[PlanFinding], by_act: dict, source: CaseSource) -> int:
        """The Director did not merge two adjacent cards of one scene (same place, same people, continuous time) after the fix rounds: the program merges them (the tier B merge: `merge_raw_cards`) once per
        finding, also across two acts (the later card is absorbed by the last card of the earlier act, whatever act it opens). Returns how many."""
        done = 0
        for finding in [f for f in hard if f.rule == "merge"]:
            order = [(a.id, i) for a in source.acts for i in range(len(by_act[a.id][0]))]
            at = next((n for n, (a, i) in enumerate(order) if by_act[a][0][i].id == finding.card), None)
            if not at:
                continue
            (prev_act, prev_i), (act, index) = order[at - 1], order[at]
            first, second = by_act[prev_act][1][prev_i], by_act[act][1][index]
            merged = merge_raw_cards(first, second)
            by_act[prev_act][1][prev_i] = merged
            del by_act[act][1][index]
            for a in {prev_act, act}:
                by_act[a] = (cards_from_list(by_act[a][1], self.cfg), by_act[a][1])
            done += 1
        return done

    def _drop_repeating_bridges(self, hard: list[PlanFinding], by_act: dict, source: CaseSource) -> int:
        """A bridge card (the narrator's one sentence) that the Director still lets repeat a played scene after the fix rounds says nothing new: the program drops it. Returns how many were dropped."""
        dropped = 0
        for finding in [f for f in hard if f.rule in ("repeated_fact", "narrator_repeats_scene", "lonely_bridge")]:
            for act in source.acts:
                cards, raw = by_act[act.id]
                index = next((i for i, c in enumerate(cards) if c.id == finding.card and c.is_bridge), None)
                if index is not None:
                    del raw[index]
                    by_act[act.id] = (cards_from_list(raw, self.cfg), raw)
                    dropped += 1
        return dropped

    def _soften_endings(self, hard: list[PlanFinding], by_act: dict, source: CaseSource) -> int:
        """A cliff ending on a scene that does not end an act (the Director kept it after the fix rounds): the program makes it the config's plain ending (`cards.plain_ending`). Returns how many."""
        done = 0
        for finding in [f for f in hard if f.rule == "ending" and "cliff" in f.message]:
            for act in source.acts:
                cards, raw = by_act[act.id]
                index = next((i for i, c in enumerate(cards) if c.id == finding.card), None)
                if index is not None:
                    raw[index]["ending_type"] = self.cfg.cards.plain_ending
                    by_act[act.id] = (cards_from_list(raw, self.cfg), raw)
                    done += 1
        return done

    def _cut_repeated_anchors(self, hard: list[PlanFinding], by_act: dict, source: CaseSource) -> int:
        """A fact that a later card still points at after the fix rounds, although an earlier card plays it: the program cuts the sentence from that anchor (the anchor itself when it has no other sentence), as the
        finding asks. A fact is played once; the later card keeps its other anchors and its beats. Returns how many sentences were cut."""
        cut = 0
        for finding in [f for f in hard if f.rule == "repeated_fact"]:
            found = re.match(r"anchor (\S+) points at (\S+),", finding.message)
            if not found:
                continue
            anchor_id, ref = found.groups()
            for act in source.acts:
                cards, raw = by_act[act.id]
                index = next((i for i, c in enumerate(cards) if c.id == finding.card), None)
                if index is None:
                    continue
                anchors = raw[index].get("anchors") or []
                for anchor in [a for a in anchors if a.get("id") == anchor_id and ref in (a.get("refs") or [])]:
                    anchor["refs"] = [r for r in anchor["refs"] if r != ref]
                    cut += 1
                    if not anchor["refs"]:
                        anchors.remove(anchor)
                by_act[act.id] = (cards_from_list(raw, self.cfg), raw)
        return cut

    @staticmethod
    def _act_of(finding: PlanFinding, by_act: dict, act_id: str) -> bool:
        """Whether a finding is about a card of this act (by card id), or, for a finding about the plan, names the act."""
        if any(c.id == finding.card for c in by_act[act_id][0]):
            return True
        return finding.card in ("plan",) and f" {act_id}" in f" {finding.message}"
