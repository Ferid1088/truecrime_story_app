"""The grammar review of a film's spoken text (owner order 2026-12-10: the texts must be grammatically correct in every language).

A strong model reads the numbered paragraphs of a spoken version, in chunks of beats like the adaptation, as a native proofreader (agent `grammar_reviewer`, prompt `audiodrama/grammar_review`, the language's checklist
from config `audiodrama.grammar_review.instructions`) and names each plain grammar error as a finding: the paragraph, the faulty snippet, the problem type, the minimal correction and a confidence. A finding is
only accepted when it is a minimal grammar fix: the snippet stands in its paragraph, the correction differs, digits and the names of the film are untouched, hesitation sounds are not lost and few words change.
What is not accepted is returned as `rejected` with its reason, never dropped silently.

Three uses: the read-only audit (`scripts/grammar_audit.py`), the gate of the adaptation (`GrammarGate`: a high-confidence finding goes back into the adaptation's repair loop by name) and `repair` (applies the
minimal corrections to an existing spoken version and saves a new version with the same structure and turn keys; it returns which paragraphs changed so the voice stage re-voices only those)."""

from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from dataclasses import dataclass, field

from app.agents.runner import run_agent
from app.agents.story import (
    _paragraphs,
    save_story_version,
    stored_sections,
    structure_without_text,
)
from app.audiodrama.agents import Staged
from app.audiodrama.dialogue import DialogueWriter
from app.audiodrama.film_perspective import KEPT
from app.audiodrama.performance import count_fillers
from app.core.ai_config import ai_config
from app.core.prompts import prompt
from app.db.models import Case, StoryVersion
from app.documentary import film_integrity
from app.services.cost_model import model_cost_eur

_WORD = re.compile(r"[\w']+")
_DIGIT = re.compile(r"\d")
_KEEP = ("perspective", "perspective_source_version_id", "adapted_from_version_id")


class GrammarReviewError(RuntimeError):
    """The review call or its answer is unusable: the stage stops with the reason, the text is not passed as reviewed."""


@dataclass(frozen=True)
class Finding:
    key: str                  # "<beat id>:<paragraph number>", the number counts from 1
    original: str
    problem_type: str
    corrected: str
    confidence: float
    why: str = ""

    @property
    def beat(self) -> str:
        return self.key.split(":")[0]

    @property
    def paragraph(self) -> int:
        return int(self.key.split(":")[1])


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    rejected: list[tuple[dict, str]] = field(default_factory=list)      # a model row that is no minimal grammar fix, with the reason
    calls: int = 0
    cost_eur: float = 0.0                              # as the ledger prices a call: the provider's cost, else the reported tokens at the configured model rate
    input_tokens: int = 0
    output_tokens: int = 0

    def merge(self, other: Report) -> None:
        self.findings += other.findings
        self.rejected += other.rejected
        self.calls += other.calls
        self.cost_eur += other.cost_eur
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens


@dataclass
class Repair:
    version: StoryVersion                              # the new version, or the old one when nothing was applied
    applied: list[Finding]
    changed: dict[str, list[int]]                      # beat id -> the paragraph numbers whose text changed (the voice stage re-voices only these)


def words_of(text: str) -> list[str]:
    return _WORD.findall(text.lower())


class GrammarReviewer(Staged):
    def __init__(self, db=None, case_id: int | None = None, gen=None):
        super().__init__(db, case_id, gen)
        self.rules = self.cfg.grammar_review

    # -- the review ------------------------------------------------------------------------------------------------------
    async def review(self, beats: dict[str, list[str]], language: str, *, names: list[str] | None = None, turns: dict[str, dict[str, str]] | None = None,
                     frozen: frozenset[str] = frozenset(), label: str = "Grammar review") -> Report:
        """The findings of the given beats (beat id -> its paragraphs) in `language`, chunked by `chunk_beats`; `frozen` keys ("B01:1") are the program's own text and are never changed."""
        if language not in self.rules.instructions:
            raise GrammarReviewError(f"no grammar checklist for the language {language} in config audiodrama.grammar_review.instructions")
        report = Report()
        ids = list(beats)
        chunks = [ids[i:i + self.rules.chunk_beats] for i in range(0, len(ids), self.rules.chunk_beats)]
        parts = await asyncio.gather(*[self._chunk(chunk, beats, language, names or [], turns or {}, frozen, f"{label} {chunk[0]}-{chunk[-1]} {language}") for chunk in chunks])
        for part in parts:
            report.merge(part)
        return report

    async def review_version(self, version: StoryVersion) -> Report:
        """The findings of a whole spoken version (the program's disclosure paragraph is not reviewed)."""
        struct = json.loads(version.narrative_structure or "{}")
        sections = stored_sections(version)
        if not sections:
            raise GrammarReviewError(f"spoken version {version.id} has no stored beats to review")
        beats = {s["id"]: _paragraphs(s["text"]) for s in sections}
        meta = struct.get("perspective") or {}
        turns = {b: {n: str(r) for n, r in rows.items()} for b, rows in (meta.get("paragraphs") or {}).items()}
        names = sorted({w for value in (meta.get("names") or {}).values() for w in _WORD.findall(str(value))})
        first = sections[0]["id"]
        frozen = frozenset({f"{first}:1"}) if beats[first] and beats[first][0] == film_integrity.disclosure(version.language, film_integrity.master_of(version)) else frozenset()
        return await self.review(beats, version.language, names=names, turns=turns, frozen=frozen, label=f"Grammar review v{version.id}")

    async def _chunk(self, chunk: list[str], beats: dict[str, list[str]], language: str, names: list[str], turns: dict[str, dict[str, str]], frozen: frozenset[str], label: str) -> Report:
        payload = {"language": language, "grammar_checklist": self.rules.instructions[language], "problem_types": self.rules.problem_types, "max_snippet_words": self.rules.max_snippet_words,
                   "names": names, "beats": [{"id": b, "paragraphs": {str(i): p for i, p in enumerate(beats[b], 1)}, "spoken_by_a_person": turns.get(b, {})} for b in chunk]}
        user = json.dumps(payload, ensure_ascii=False)
        data, res = await self._run(label, lambda: run_agent("grammar_reviewer", self.gen, user, system=prompt("audiodrama/grammar_review"), prefix=DialogueWriter._prefix(language),
                                                             cache_key=f"grammar{self.case_id or ''}:{language}"), "grammar_reviewer")
        rows = data.get("findings") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise GrammarReviewError(f"{label}: the answer has no list «findings»")
        report = Report(calls=1, cost_eur=self._cost_eur(res), input_tokens=getattr(res, "input_tokens", None) or 0, output_tokens=getattr(res, "output_tokens", None) or 0)
        seen: set[tuple[str, str]] = set()
        for row in rows:
            finding, why = self._finding(row, {b: beats[b] for b in chunk}, language, names, frozen)
            if why:
                report.rejected.append((row if isinstance(row, dict) else {"row": str(row)}, why))
            elif (finding.key, finding.original) not in seen:
                seen.add((finding.key, finding.original))
                report.findings.append(finding)
        return report

    @staticmethod
    def _cost_eur(res) -> float:
        if getattr(res, "cost_usd", None) is not None:
            return float(res.cost_usd) * ai_config.budget.usd_to_eur
        return model_cost_eur(res.model, res.input_tokens, res.output_tokens, cached_tokens=res.cached_tokens, cache_write_tokens=res.cache_write_tokens) or 0.0

    def _finding(self, row, beats: dict[str, list[str]], language: str, names: list[str], frozen: frozenset[str]) -> tuple[Finding | None, str]:
        """The finding of a model row, or the reason it is no minimal grammar fix."""
        if not isinstance(row, dict):
            return None, "not an object"
        key, original, corrected = str(row.get("key") or "").strip(), str(row.get("original_snippet") or ""), str(row.get("corrected_snippet") or "")
        try:
            confidence = float(row.get("confidence"))
        except (TypeError, ValueError):
            return None, "no confidence"
        beat, _, number = key.partition(":")
        if beat not in beats or not number.isdigit() or not 1 <= int(number) <= len(beats[beat]):
            return None, f"the key «{key}» is no paragraph of this chunk"
        if confidence < self.rules.min_confidence_report:
            return None, f"confidence {confidence:g} is below the reporting floor {self.rules.min_confidence_report:g}"
        if key in frozen:
            return None, "the program's own paragraph"
        problem_type = str(row.get("problem_type") or "").strip().lower()
        if problem_type not in self.rules.problem_types:
            return None, f"unknown problem type «{problem_type}»"
        text = beats[beat][int(number) - 1]
        why = self._minimal(text, original, corrected, language, names)
        return (None, why) if why else (Finding(key, original, problem_type, corrected, confidence, str(row.get("why") or "")), "")

    def _minimal(self, text: str, original: str, corrected: str, language: str, names: list[str]) -> str:
        if not original.strip() or not corrected.strip() or original == corrected:
            return "empty or unchanged snippet"
        if text.count(original) != 1:
            return "the snippet does not stand exactly once in the paragraph"
        before, after = words_of(original), words_of(corrected)
        if len(before) > self.rules.max_snippet_words:
            return f"the snippet has more than {self.rules.max_snippet_words} words"
        if _DIGIT.findall(original) != _DIGIT.findall(corrected):
            return "digits changed"
        lost = [w for w in names if w.lower() in before and w.lower() not in after]
        if lost:
            return f"a name of the film is lost: {', '.join(lost)}"
        if count_fillers(corrected, self.cfg, language) < count_fillers(original, self.cfg, language):
            return "a hesitation sound is lost"
        gone = sum((Counter(before) - Counter(after)).values())
        if gone > self.rules.max_changed_words:
            return f"more than {self.rules.max_changed_words} words disappear: a grammar fix is minimal"
        return ""

    # -- the correction ----------------------------------------------------------------------------------------------------
    @staticmethod
    def apply(paragraphs: dict[str, list[str]], findings: list[Finding]) -> tuple[dict[str, list[str]], list[Finding]]:
        """The beats with the findings applied (a snippet that no longer stands once, because a finding before it changed the words, is not applied) and the findings that were applied."""
        out = {b: list(rows) for b, rows in paragraphs.items()}
        done: list[Finding] = []
        for f in findings:
            text = out[f.beat][f.paragraph - 1]
            if text.count(f.original) == 1:
                out[f.beat][f.paragraph - 1] = text.replace(f.original, f.corrected)
                done.append(f)
        return out, done

    def repair(self, db, case: Case, version: StoryVersion, report: Report) -> Repair:
        """A new spoken version of the same language with the findings of at least `min_confidence_repair` applied (same sections, paragraph counts and perspective metadata, so the turn keys stay), saved like the
        adaptation saves; `changed` names the paragraphs whose words changed. Nothing to apply returns the old version."""
        sections = stored_sections(version)
        paragraphs = {s["id"]: _paragraphs(s["text"]) for s in sections}
        wanted = [f for f in report.findings if f.confidence >= self.rules.min_confidence_repair]
        fixed, applied = self.apply(paragraphs, wanted)
        if not applied:
            return Repair(version, [], {})
        changed: dict[str, list[int]] = {}
        for f in applied:
            changed.setdefault(f.beat, [])
            if f.paragraph not in changed[f.beat]:
                changed[f.beat].append(f.paragraph)
        struct = json.loads(version.narrative_structure or "{}")
        master = db.get(StoryVersion, version.master_version_id)
        new = [{"id": s["id"], "text": "\n\n".join(fixed[s["id"]])} for s in sections]
        extra = {**{k: struct[k] for k in KEPT if k in struct}, **{k: struct[k] for k in _KEEP if k in struct}, "grammar_reviewed_from_version_id": version.id,
                 "grammar_changed_paragraphs": {b: sorted(n) for b, n in changed.items()}}
        saved = save_story_version(
            db, case, structure_without_text(json.loads(master.narrative_structure or "{}")), new, "\n\n".join(s["text"] for s in new), 0.0, None, "not_evaluated",
            json.loads(version.critic_notes or "{}"), version.language, None, kind="spoken", writer_prompt="audiodrama/grammar_review", master_version_id=master.id,
            native_quality_score=version.native_quality_score, semantic_consistency_score=version.semantic_consistency_score,
            factual_consistency_score=version.factual_consistency_score, extra_structure=extra)
        film_integrity.assert_clean(db, case, saved, version.language)
        return Repair(saved, applied, {b: sorted(n) for b, n in changed.items()})


class GrammarGate:
    """The gate of the adaptation: a mixin of `FilmAdaptation` whose `_grammar_refusals` hands the grammar findings of newly accepted beats back to the repair loop, by name."""

    async def _grammar_refusals(self, accepted: dict[str, list[str]], todo: list[str], language: str, meta: dict) -> list[str]:
        """The beats of `todo` that were accepted this round are read by the grammar review; a beat with a finding of at least `min_confidence_gate` leaves `accepted` and is refused with the snippet and its
        correction. A failing review call raises (`GrammarReviewError` or the provider's error): the stage fails, the beat is never passed unreviewed."""
        rules = ai_config.audiodrama_settings().grammar_review
        beats = {b: accepted[b] for b in todo if b in accepted}
        if not rules.gate.enabled or language not in rules.gate.languages or not beats:
            return []
        reviewer = GrammarReviewer(self.db, self.case_id, self.gen)
        names = sorted({w for value in self.written_names.values() for w in _WORD.findall(str(value))})
        turns = {b: {n: str(r) for n, r in (meta["paragraphs"].get(b) or {}).items()} for b in beats}
        report = await reviewer.review(beats, language, names=names, turns=turns, label=f"Grammar gate {next(iter(beats))}")
        refused: list[str] = []
        for f in report.findings:
            if f.confidence >= rules.min_confidence_gate and f.beat in accepted:
                accepted.pop(f.beat)
            if f.confidence >= rules.min_confidence_gate:
                refused.append(f"{f.beat}: grammar, paragraph {f.paragraph}: «{f.original}» should read «{f.corrected}» ({f.problem_type}: {f.why}); change only this, keep everything else word for word")
        return refused
