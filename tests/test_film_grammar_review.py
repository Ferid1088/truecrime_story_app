"""The grammar review of a spoken text: a plain grammar error is found and minimally corrected, nothing else changes, a failed review is a failed stage."""

from __future__ import annotations

import asyncio
import json

import pytest
from test_film_adaptation import ByBeat, english_with_turn, german
from test_film_perspective import ScriptedGen

from app.agents.story import _paragraphs, stored_sections
from app.audiodrama.film_adapt import AdaptationError, FilmAdaptation
from app.audiodrama.grammar_review import GrammarReviewer, GrammarReviewError
from app.core.ai_config import ai_config
from app.providers.generation.base import GenerationResult

FAULTY = "Zweiter Absatz: wir fuhren mit die Boote hinaus und die Nacht war ruhig. Arlo sah die Lampe von Marsh Light über dem Wasser verlöschen."
FIXED = FAULTY.replace("mit die Boote", "mit den Booten")


def row(key="B02:2", original="mit die Boote", corrected="mit den Booten", problem="case", confidence=0.95, why="mit takes the dative plural"):
    return {"key": key, "original_snippet": original, "problem_type": problem, "corrected_snippet": corrected, "confidence": confidence, "why": why}


class Reviewer(ByBeat):
    """The adaptation's model for the beats, and a scripted answer (one per call) for the grammar reviewer."""

    def __init__(self, full, grammar):
        super().__init__(full)
        self.grammar, self.grammar_calls = list(grammar), []

    async def generate_structured(self, role, system, user, **extra):
        if role != "grammar_reviewer" or json.loads(user).get("gender_review"):
            return await super().generate_structured(role, system, user, **extra)
        self.grammar_calls.append(json.loads(user))
        data = self.grammar.pop(0) if len(self.grammar) > 1 else self.grammar[0]
        return data, GenerationResult(text=json.dumps(data), model="fake", provider="fake", cost_usd=0.01)


def faulty_german(source):
    full = german(source)
    full["beats"][1]["paragraphs"][1] = FAULTY          # beat B02, paragraph 2 (the English beats have three paragraphs)
    return full


def adapted(db, grammar, rounds_of_review=None):
    case, master, source = english_with_turn(db)
    full = faulty_german(source)
    gen = Reviewer(full, grammar)
    version = asyncio.run(FilmAdaptation(db, case.id, gen).adapt(db, case, master, source, "de"))
    return case, master, source, version, gen, full


def text_of(version):
    return {s["id"]: _paragraphs(s["text"]) for s in stored_sections(version)}


def audit(db, version, answer):
    gen = ScriptedGen([answer])
    return asyncio.run(GrammarReviewer(db, None, gen).review_version(version)), gen


def test_a_wrong_german_case_is_flagged_and_the_repair_corrects_only_it(db_session):
    case, master, source, version, _, _ = adapted(db_session, [{"findings": []}])
    report, gen = audit(db_session, version, {"findings": [row()]})
    assert [(f.key, f.original, f.corrected, f.problem_type) for f in report.findings] == [("B02:2", "mit die Boote", "mit den Booten", "case")] and report.rejected == []
    assert gen.calls[0]["grammar_checklist"] == ai_config.audiodrama_settings().grammar_review.instructions["de"] and "Dativ" in gen.calls[0]["grammar_checklist"]
    fixed = GrammarReviewer(db_session).repair(db_session, case, version, report)
    before, after = text_of(version), text_of(fixed.version)
    assert after["B02"][1] == FIXED
    assert {b: p for b, p in after.items() if b != "B02"} == {b: p for b, p in before.items() if b != "B02"} and after["B02"][0] == before["B02"][0] and after["B02"][2] == before["B02"][2]
    assert fixed.changed == {"B02": [2]}



def test_the_repair_keeps_the_perspective_metadata_and_the_turn_keys(db_session):
    case, master, source, version, _, _ = adapted(db_session, [{"findings": []}])
    report, _ = audit(db_session, version, {"findings": [row()]})
    fixed = GrammarReviewer(db_session).repair(db_session, case, version, report).version
    old, new = json.loads(version.narrative_structure), json.loads(fixed.narrative_structure)
    assert fixed.id != version.id and fixed.language == "de" and fixed.kind == "spoken" and fixed.master_version_id == version.master_version_id
    assert new["perspective"] == old["perspective"] and new["perspective"]["paragraphs"] == old["perspective"]["paragraphs"] and new["grammar_reviewed_from_version_id"] == version.id
    assert [s["id"] for s in stored_sections(fixed)] == [s["id"] for s in stored_sections(version)]
    assert [len(p) for p in text_of(fixed).values()] == [len(p) for p in text_of(version).values()]


def test_a_finding_below_the_repair_confidence_is_reported_but_not_applied(db_session):
    case, master, source, version, _, _ = adapted(db_session, [{"findings": []}])
    report, _ = audit(db_session, version, {"findings": [row(confidence=0.6)]})
    assert len(report.findings) == 1
    assert GrammarReviewer(db_session).repair(db_session, case, version, report).version.id == version.id


@pytest.mark.parametrize("bad, reason", [
    (row(original="mit das Boot"), "exactly once"),
    (row(corrected="mit die Boote"), "unchanged"),
    (row(corrected="mit den 3 Booten"), "digits"),
    (row(problem="vibes"), "problem type"),
    (row(key="B99:1"), "no paragraph"),
    (row(confidence=0.2), "reporting floor"),
    (row(original="wir fuhren mit die Boote hinaus und", corrected="ganz anders wurde von vielen neuen Dingen erzaehlt"), "grammar fix is minimal"),
])
def test_a_row_that_is_no_minimal_grammar_fix_is_rejected_with_its_reason(db_session, bad, reason):
    case, master, source, version, _, _ = adapted(db_session, [{"findings": []}])
    report, _ = audit(db_session, version, {"findings": [bad]})
    assert report.findings == [] and len(report.rejected) == 1 and reason in report.rejected[0][1]


def test_a_lost_name_or_hesitation_sound_is_rejected(db_session):
    case, master, source, version, _, _ = adapted(db_session, [{"findings": []}])
    sentence = "Ähm... ich stand auf der Galerie, Arlo nennen sie mich, und die Lampe von Marsh Light ging einfach aus."
    reviewer = GrammarReviewer(db_session)
    assert "name" in reviewer._minimal(sentence, "Arlo nennen sie mich", "Anton nennen sie mich", "de", ["Arlo"])
    assert "hesitation" in reviewer._minimal(sentence, "Ähm... ich stand", "ich stand", "de", [])


def test_the_programs_disclosure_paragraph_is_never_reviewed(db_session):
    case, master, source, version, _, _ = adapted(db_session, [{"findings": []}])
    first = text_of(version)["B01"][0]
    report, _ = audit(db_session, version, {"findings": [row(key="B01:1", original=first.split()[0], corrected=first.split()[0].upper())]})
    assert report.findings == [] and "program's own" in report.rejected[0][1]


def test_an_answer_without_findings_list_and_an_unknown_language_stop_the_review(db_session):
    case, master, source, version, _, _ = adapted(db_session, [{"findings": []}])
    with pytest.raises(GrammarReviewError, match="findings"):
        audit(db_session, version, {"nothing": 1})
    with pytest.raises(GrammarReviewError, match="checklist"):
        asyncio.run(GrammarReviewer(db_session, None, ScriptedGen([{}])).review({"B01": ["x"]}, "xx"))


def test_the_gate_sends_a_high_confidence_finding_back_into_the_repair_loop_by_name(db_session):
    case, master, source = english_with_turn(db_session)
    full = faulty_german(source)
    fixed = json.loads(json.dumps(full))
    fixed["beats"][1]["paragraphs"][1] = FIXED

    class Switching(Reviewer):
        async def generate_structured(self, role, system, user, **extra):
            if role != "grammar_reviewer" and json.loads(user).get("your_last_answer_was_refused_fix_this"):
                self.full = fixed
            return await super().generate_structured(role, system, user, **extra)

    gen = Switching(full, [{"findings": [row()]}, {"findings": []}])
    version = asyncio.run(FilmAdaptation(db_session, case.id, gen).adapt(db_session, case, master, source, "de"))
    adaptation_calls = [c for c in gen.calls if not c.get("gender_review")]
    refusal = " ".join(adaptation_calls[1]["your_last_answer_was_refused_fix_this"])
    assert "«mit die Boote» should read «mit den Booten»" in refusal and refusal.startswith("B02: grammar, paragraph 2")
    assert text_of(version)["B02"][1] == FIXED


def test_a_low_confidence_finding_does_not_stop_the_adaptation(db_session):
    _, _, _, version, gen, _ = adapted(db_session, [{"findings": [row(confidence=0.6)]}])
    assert version.language == "de" and gen.grammar_calls


def test_a_failed_review_call_fails_the_stage_and_is_never_skipped(db_session):
    case, master, source = english_with_turn(db_session)
    gen = Reviewer(faulty_german(source), [{"unexpected": True}])
    with pytest.raises(GrammarReviewError):
        asyncio.run(FilmAdaptation(db_session, case.id, gen).adapt(db_session, case, master, source, "de"))


def test_a_refused_grammar_finding_that_is_never_fixed_ends_in_the_adaptation_error(db_session):
    case, master, source = english_with_turn(db_session)
    gen = Reviewer(faulty_german(source), [{"findings": [row()]}])
    with pytest.raises(AdaptationError, match="grammar"):
        asyncio.run(FilmAdaptation(db_session, case.id, gen).adapt(db_session, case, master, source, "de"))


def test_the_agent_the_model_role_and_the_checklists_of_every_language_exist():
    cfg = ai_config.audiodrama_settings().grammar_review
    assert ai_config.agents["grammar_reviewer"].role == "grammar_reviewer" and ai_config.agents["grammar_reviewer"].output == "json"
    assert set(cfg.instructions) >= {"de", "ar", "es", "it", "fr", "pt", "tr", "en"} and set(cfg.gate.languages) <= set(cfg.instructions)
