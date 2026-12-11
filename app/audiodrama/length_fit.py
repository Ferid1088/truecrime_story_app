"""The condense step of an adapted film text (owner order 2026-12-10, case 448: the adapted Arabic and French texts were longer than the 45 minute limit while the English film runs 37): a finished spoken version
is shortened to the estimate `length_fit.target_minutes` by trimming only low-value NARRATOR wording inside its paragraphs (repetition, filler, redundant clauses). Every fact, name, number, beat id, paragraph, turn
(role, gender, voice) and the disclosure paragraph stay; a person's own turn is shortened only in the last pass when the narrator's words are not enough (config `audiodrama.length_fit.last_resort_turns`).

One model call per chunk of beats (agent `audiodrama_length_fit`, the premium reviewer route), strict JSON: the paragraphs it changed. Each change is checked in code (names and digits identical, one line,
shorter, at least `min_paragraph_share` of the original words, no hesitation sound lost, no new gender disagreement) and refused with its reason; the refused answer goes back to the model. The changed
beats are read by the grammar reviewer and its confident minimal fixes in changed paragraphs are applied. A text that is still too long after the passes is an error, never saved as if it fitted. The result is
a NEW spoken version (the old one stays) with the perspective data of the old one; `length_fit.changed` lists the paragraphs whose text is new."""

from __future__ import annotations

import asyncio
import json
import math
import re
from dataclasses import dataclass, field

from app.agents.runner import run_agent
from app.agents.story import (
    _paragraphs,
    save_story_version,
    stored_sections,
    structure_without_text,
)
from app.audiodrama.agents import Staged
from app.audiodrama.film_adapt import names_of
from app.audiodrama.film_perspective import KEPT
from app.audiodrama.grammar_review import GrammarReviewer, GrammarReviewError
from app.audiodrama.performance import count_fillers
from app.audiodrama.text_gender import TextGender
from app.core.prompts import prompt
from app.db.models import Case, StoryVersion
from app.documentary import film_integrity
from app.documentary.film_length import estimate_film_minutes, target_minutes, word_budget

_WORD = re.compile(r"[\w']+")
_NUMBER = re.compile(r"\d+")


class LengthFitError(RuntimeError):
    """The text cannot be brought to the target length by the allowed cuts: nothing is saved and the numbers are named."""


@dataclass
class Spend:
    calls: int = 0
    cost_eur: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0

    def add(self, res) -> None:
        self.calls += 1
        self.cost_eur += GrammarReviewer._cost_eur(res)
        self.input_tokens += getattr(res, "input_tokens", None) or 0
        self.output_tokens += getattr(res, "output_tokens", None) or 0


@dataclass
class Result:
    version: StoryVersion
    changed: list[tuple[str, int]]
    words_before: int
    words_after: int
    minutes_before: float
    minutes_after: float
    budget_words: int
    spend: Spend = field(default_factory=Spend)


class LengthFit(Staged):
    def __init__(self, db=None, case_id: int | None = None, gen=None):
        super().__init__(db, case_id, gen)
        self.rules = self.cfg.length_fit
        self.spend = Spend()

    def default_target(self) -> float:
        """The estimate a text is brought to: the case's own (its film-length ceiling less the margin), else the configured one."""
        return target_minutes(self.db.get(Case, self.case_id))

    def budget_words(self, version: StoryVersion, target_minutes: float | None = None) -> int:
        """The most words the text may have for the target estimate (the audio plan's pauses are the measured allowance of the config)."""
        paragraphs = sum(len(_paragraphs(s["text"])) for s in stored_sections(version))
        return word_budget(version.language, paragraphs, target_minutes or self.default_target(), self.rules.plan_pause_minutes)

    def plan(self, version: StoryVersion, audio_plan: dict | None) -> dict:
        """The dry run (no model call): the estimate now, the words the target allows and how many must go."""
        words = len(version.story_text.split())
        budget = self.budget_words(version)
        return {"minutes": estimate_film_minutes(version, audio_plan), "words": words, "budget_words": budget, "words_to_cut": max(0, words - budget), "target_minutes": self.default_target()}

    async def fit(self, db, case: Case, master: StoryVersion, version: StoryVersion, audio_plan: dict | None, target_minutes: float | None = None) -> Result:
        target = target_minutes or self.default_target()
        struct = json.loads(version.narrative_structure or "{}")
        meta = struct.get("perspective")
        if not meta:
            raise LengthFitError(f"the spoken version {version.id} has no perspective data: only a finished film text with its turns is condensed")
        language = version.language
        original = {s["id"]: _paragraphs(s["text"]) for s in stored_sections(version)}
        current = {b: list(rows) for b, rows in original.items()}
        before_words, before_minutes = len(version.story_text.split()), estimate_film_minutes(version, audio_plan)
        budget = word_budget(language, sum(len(r) for r in original.values()), target, self.rules.plan_pause_minutes)
        first = next(iter(original))
        frozen = {(first, 1)} if original[first] and original[first][0] == film_integrity.disclosure(language, master) else set()
        run = _Run(self, language, meta, original, current, frozen)
        for number in range(self.rules.max_passes):
            excess = sum(len(p.split()) for rows in current.values() for p in rows) - budget
            if excess <= 0:
                break
            await run.pass_(excess, last=number == self.rules.max_passes - 1 and self.rules.last_resort_turns)
        words = sum(len(p.split()) for rows in current.values() for p in rows)
        if words > budget:
            raise LengthFitError(f"version {version.id} ({language}) still has {words} words after {self.rules.max_passes} passes, the target {target:g} min allows {budget}: {words - budget} words more must go; nothing saved")
        await self._grammar(current, run, language, meta, frozen)
        words = sum(len(p.split()) for rows in current.values() for p in rows)
        if words > budget:
            raise LengthFitError(f"after the grammar fixes version {version.id} ({language}) has {words} words, the target {target:g} min allows {budget}; nothing saved")
        changed = sorted((b, n) for b, rows in current.items() for n, p in enumerate(rows, 1) if p != original[b][n - 1])
        saved = self._save(db, case, master, version, struct, current, changed, {"words_before": before_words, "target_minutes": target})
        after_minutes = estimate_film_minutes(saved, audio_plan)
        if after_minutes > target:
            raise LengthFitError(f"the saved version {saved.id} is estimated at {after_minutes} min, over the target {target:g}")
        return Result(saved, changed, before_words, len(saved.story_text.split()), before_minutes, after_minutes, budget, self.spend)

    async def _grammar(self, current: dict[str, list[str]], run: _Run, language: str, meta: dict, frozen: set[tuple[str, int]]) -> None:
        """The grammar reviewer reads the beats that changed; its confident minimal fixes in the changed paragraphs are applied (it never touches the program's own paragraph)."""
        touched = {b for b, rows in current.items() if any(p != run.original[b][n - 1] for n, p in enumerate(rows, 1))}
        if not touched:
            return
        reviewer = GrammarReviewer(self.db, self.case_id, self.gen)
        names = sorted({w for value in (meta.get("names") or {}).values() for w in _WORD.findall(str(value))})
        turns = {b: {n: str(r) for n, r in (meta["paragraphs"].get(b) or {}).items()} for b in touched}
        try:
            report = await reviewer.review({b: current[b] for b in touched}, language, names=names, turns=turns, frozen=frozenset(f"{b}:{n}" for b, n in frozen), label=f"Length fit grammar {language}")
        except GrammarReviewError as error:
            raise LengthFitError(f"the grammar review of the condensed text failed: {error}") from error
        self.spend.calls += report.calls
        self.spend.cost_eur += report.cost_eur
        self.spend.input_tokens += report.input_tokens
        self.spend.output_tokens += report.output_tokens
        wanted = [f for f in report.findings if f.confidence >= reviewer.rules.min_confidence_repair and current[f.beat][f.paragraph - 1] != run.original[f.beat][f.paragraph - 1]]
        fixed, _ = reviewer.apply({b: current[b] for b in touched}, wanted)
        current.update(fixed)

    def _save(self, db, case: Case, master: StoryVersion, version: StoryVersion, struct: dict, current: dict[str, list[str]], changed: list[tuple[str, int]], facts: dict) -> StoryVersion:
        sections = [{"id": s["id"], "text": "\n\n".join(current[s["id"]])} for s in stored_sections(version)]
        saved = save_story_version(
            db, case, structure_without_text(json.loads(master.narrative_structure or "{}")), sections, "\n\n".join(s["text"] for s in sections), 0.0, None, "not_evaluated", json.loads(version.critic_notes or "{}"),
            version.language, None, kind="spoken", writer_prompt="audiodrama/film_length_fit", master_version_id=master.id, native_quality_score=version.native_quality_score,
            semantic_consistency_score=version.semantic_consistency_score, factual_consistency_score=version.factual_consistency_score,
            extra_structure={**{k: struct[k] for k in KEPT if k in struct}, "perspective": struct["perspective"], "perspective_source_version_id": struct.get("perspective_source_version_id"),
                             "adapted_from_version_id": struct.get("adapted_from_version_id"), "length_fit": {"from": version.id, "changed": [list(c) for c in changed], **facts}})
        saved = film_integrity.ensure_disclosure(db, case, master, saved, version.language)
        film_integrity.assert_clean(db, case, saved, version.language)
        return saved


class _Run:
    """The working state of one condense run: the original and the current paragraphs, the people, the checks of one change and the chunked calls."""

    def __init__(self, owner: LengthFit, language: str, meta: dict, original: dict[str, list[str]], current: dict[str, list[str]], frozen: set[tuple[str, int]]):
        self.owner, self.rules, self.language, self.meta = owner, owner.rules, language, meta
        self.original, self.current, self.frozen = original, current, frozen
        self.gender = TextGender(language, owner.cfg)
        self.kept_names = [str(v) for v in (meta.get("names") or {}).values() if v]

    # -- the passes -------------------------------------------------------------------------------------------------------------
    def _headroom(self, beat: str, n: int) -> int:
        """How many more words a paragraph may lose: it keeps `min_paragraph_share` of its ORIGINAL words."""
        floor = math.ceil(len(self.original[beat][n - 1].split()) * self.rules.min_paragraph_share)
        return max(0, len(self.current[beat][n - 1].split()) - floor)

    def _open(self, beat: str, n: int, last: bool) -> bool:
        return (beat, n) not in self.frozen and (last or str(n) not in (self.meta["paragraphs"].get(beat) or {}))

    async def pass_(self, excess: int, last: bool) -> None:
        room = {b: sum(self._headroom(b, n) for n in range(1, len(rows) + 1) if self._open(b, n, last)) for b, rows in self.current.items()}
        total = sum(room.values())
        if total < excess:
            raise LengthFitError(f"{excess} words must go but the paragraphs that may change can lose only {total} (each keeps {self.rules.min_paragraph_share:.0%} of its words)" + ("" if last else "; a person's turns are not touched before the last pass"))
        ids = [b for b in self.current if room[b]]
        chunks = [ids[i:i + self.rules.chunk_beats] for i in range(0, len(ids), self.rules.chunk_beats)]
        await asyncio.gather(*[self._chunk(c, math.ceil(excess * self.rules.ask_overshoot * sum(room[b] for b in c) / total), last) for c in chunks])

    # -- one chunk ----------------------------------------------------------------------------------------------------------------
    def _payload(self, chunk: list[str], need: int, last: bool, refused: list[str], saved: int) -> dict:
        turns = self.meta["paragraphs"]
        beats = {}
        for b in chunk:
            rows = {}
            for n, text in enumerate(self.current[b], 1):
                role = (turns.get(b) or {}).get(str(n))
                nxt = (turns.get(b) or {}).get(str(n + 1))
                rows[str(n)] = {"text": text, "words": len(text.split()), "fewest_words": math.ceil(len(self.original[b][n - 1].split()) * self.rules.min_paragraph_share), "speaker": role or "narrator",
                                "may_change": self._open(b, n, last), "hands_over_to": nxt if not role else None}
            beats[b] = rows
        return {"language": self.language, "gender_agreement": self.owner.cfg.film_adaptation.gender_agreement[self.language].note, "words_to_cut": max(0, need - saved), "beats": beats,
                "your_last_answer_was_refused_fix_this": refused}

    async def _chunk(self, chunk: list[str], need: int, last: bool) -> None:
        refused: list[str] = []
        saved = 0
        agent = self.rules.agent
        for _ in range(self.rules.max_rounds + 1):
            user = json.dumps(self._payload(chunk, need, last, refused, saved), ensure_ascii=False)
            label = f"Length fit {chunk[0]}-{chunk[-1]} {self.language}"
            data, res = await self.owner._run(label, lambda user=user: run_agent(agent, self.owner.gen, user, system=prompt("audiodrama/film_length_fit")), "grammar_reviewer")
            self.owner.spend.add(res)
            changes = data.get("changes") if isinstance(data, dict) else None
            if not isinstance(changes, dict):
                raise LengthFitError(f"{label}: the answer has no object «changes»")
            refused = []
            for key, text in changes.items():
                beat, _, number = str(key).partition(":")
                if beat not in chunk or not number.isdigit() or not 1 <= int(number) <= len(self.current[beat]):
                    refused.append(f"{key}: not a paragraph of these beats")
                    continue
                n, new = int(number), str(text).strip()
                if why := self._refusals(beat, n, new, last):
                    refused.append(f"{key}: " + "; ".join(why))
                    continue
                saved += len(self.current[beat][n - 1].split()) - len(new.split())
                self.current[beat][n - 1] = new
            if saved >= need:
                return

    # -- the checks of one change -------------------------------------------------------------------------------------------------------
    def _refusals(self, beat: str, n: int, new: str, last: bool) -> list[str]:
        old, why = self.current[beat][n - 1], []
        if not self._open(beat, n, last):
            return ["this paragraph may not change"]
        if not new or "\n" in new:
            return ["give the one paragraph on one line"]
        floor = math.ceil(len(self.original[beat][n - 1].split()) * self.rules.min_paragraph_share)
        if len(new.split()) >= len(old.split()):
            why.append("not shorter than the text you were given")
        if len(new.split()) < floor:
            why.append(f"{len(new.split())} words, at least {floor} must stay")
        if missing := [name for name in names_of(old) if name not in names_of(new)] + [v for v in self.kept_names if v in old and v not in new]:
            why.append(f"a name was lost: {', '.join(missing)}; names stay exactly as they are")
        if _NUMBER.findall(old) != _NUMBER.findall(new):
            why.append("a number changed")
        if count_fillers(new, self.owner.cfg, self.language) < count_fillers(old, self.owner.cfg, self.language):
            why.append("a hesitation sound of a person's turn was lost")
        why += self._gender_problems(beat, n, old, new)
        return why

    def _gender_problems(self, beat: str, n: int, old: str, new: str) -> list[str]:
        """A form that disagrees with the person's gender and was not in the old text is new damage of the cut."""
        roles, turns, why = self.meta["roles"], self.meta["paragraphs"].get(beat) or {}, []
        if (role := turns.get(str(n))) is not None:
            gender = str(roles[role].get("gender") or "")
            was = {w.word for w in self.gender.first_person(old, gender)}
            why += [f"the speaker is {gender}: «{w.word}» must be «{w.should_be}»" for w in self.gender.first_person(new, gender) if w.word not in was]
        for title, spec in roles.items():
            gender = str(spec.get("gender") or "")
            was = {w.word for w in self.gender.about_person(old, title, gender)}
            why += [f"about «{title}» ({gender}): «{w.word}» must be «{w.should_be}»" for w in self.gender.about_person(new, title, gender) if w.word not in was]
        return why
