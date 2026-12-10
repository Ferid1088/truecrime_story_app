"""The condense step (owner order 2026-12-10): an adapted text that is too long is shortened in narrator wording only, in a new spoken version; names, numbers, paragraphs and the people's data stay; a text that cannot
be brought under the budget is an error that saves nothing. The same budget is told to the adaptation and checked per chunk of beats."""

from __future__ import annotations

import asyncio
import json

import pytest
from test_film_adaptation import ByBeat, english_with_turn, german
from test_film_perspective import ScriptedGen, speakers_of

from app.agents.story import stored_sections
from app.audiodrama import length_fit as LF
from app.audiodrama.film_adapt import AdaptationError, FilmAdaptation
from app.audiodrama.length_fit import LengthFit, LengthFitError
from app.core.ai_config import ai_config
from app.db.models import StoryVersion
from app.documentary import film_length
from app.documentary.spoken_lineage import parent_id
from app.providers.generation.base import GenerationResult

CFG = ai_config.audiodrama_settings()
LONG = " und die Boote waren draußen"
SHORT = " und die Boote draußen"


class Condenser(ScriptedGen):
    """Answers the condense calls: every paragraph that may change loses one word; `mistake` makes the first answer one wrong change in one named way."""

    def __init__(self, mistake=None):
        super().__init__([{}])
        self.mistake, self.asked = mistake, []

    async def generate_structured(self, role, system, user, **extra):
        asked = json.loads(user)
        if "words_to_cut" not in asked:
            return {"findings": []}, GenerationResult(text="{}", model="fake", provider="fake")
        self.calls.append(asked)
        changes = {}
        for beat, rows in asked["beats"].items():
            for n, row in rows.items():
                if row["may_change"] and LONG in row["text"]:
                    changes[f"{beat}:{n}"] = row["text"].replace(LONG, SHORT)
        if self.mistake and len(self.calls) == 1:
            key = "B02:2"
            changes = {key: {"name": changes[key].replace("Arlo", "Er"), "number": changes[key] + " 3", "grown": changes[key] + " und noch mehr Worte"}[self.mistake]}
        data = {"changes": changes}
        return data, GenerationResult(text=json.dumps(data), model="fake", provider="fake", input_tokens=10, output_tokens=5)


def adapted(db):
    case, master, source = english_with_turn(db)
    version = asyncio.run(FilmAdaptation(db, case.id, ByBeat(german(source))).adapt(db, case, master, source, "de"))
    return case, master, version


def words(version):
    return len(version.story_text.split())


def cut_by(monkeypatch, version, cut):
    monkeypatch.setattr(LF, "word_budget", lambda *a: words(version) - cut)


def test_a_text_over_the_budget_gets_a_new_shorter_version_with_the_same_structure_and_people(db_session, monkeypatch):
    case, master, version = adapted(db_session)
    cut_by(monkeypatch, version, 3)
    gen = Condenser()
    result = asyncio.run(LengthFit(db_session, case.id, gen).fit(db_session, case, master, version, None))
    new = result.version
    assert new.id != version.id and db_session.get(StoryVersion, version.id).story_text == version.story_text and new.kind == "spoken" and new.language == "de"
    assert words(new) == result.words_after <= words(version) - 3 and result.words_before == words(version)
    old, fresh = {s["id"]: s["text"].split("\n\n") for s in stored_sections(version)}, {s["id"]: s["text"].split("\n\n") for s in stored_sections(new)}
    assert {b: len(r) for b, r in old.items()} == {b: len(r) for b, r in fresh.items()}
    assert fresh["B03"][1:] == old["B03"][1:]                                           # the person's turns were not touched
    assert speakers_of(new) == speakers_of(version) and json.loads(new.narrative_structure)["adapted_from_version_id"] == json.loads(version.narrative_structure)["adapted_from_version_id"]
    marker = json.loads(new.narrative_structure)["length_fit"]
    assert marker["from"] == version.id and sorted(map(tuple, marker["changed"])) == result.changed and result.changed and parent_id(new) == version.id
    assert all(old[b][n - 1] != fresh[b][n - 1] for b, n in result.changed) and result.spend.calls >= 1 and result.spend.input_tokens > 0


def test_no_person_turn_and_no_first_paragraph_is_offered_for_change_before_the_last_pass(db_session, monkeypatch):
    case, master, version = adapted(db_session)
    cut_by(monkeypatch, version, 3)
    gen = Condenser()
    asyncio.run(LengthFit(db_session, case.id, gen).fit(db_session, case, master, version, None))
    rows = {b: r for call in gen.calls for b, r in call["beats"].items()}
    assert rows["B03"]["2"]["may_change"] is False and rows["B03"]["3"]["may_change"] is False and rows["B03"]["1"]["hands_over_to"] == "der Wärter"
    assert rows["B03"]["1"]["may_change"] is True and rows["B03"]["1"]["fewest_words"] <= rows["B03"]["1"]["words"]


@pytest.mark.parametrize("mistake, reason", [("name", "a name was lost"), ("number", "a number changed"), ("grown", "not shorter")])
def test_a_change_that_loses_a_name_changes_a_number_or_grows_is_refused_with_the_reason_and_given_back(db_session, monkeypatch, mistake, reason):
    case, master, version = adapted(db_session)
    cut_by(monkeypatch, version, 3)
    gen = Condenser(mistake)
    result = asyncio.run(LengthFit(db_session, case.id, gen).fit(db_session, case, master, version, None))
    retry = next(c for c in gen.calls if c["your_last_answer_was_refused_fix_this"])
    assert any(reason in line and line.startswith("B02:") for line in retry["your_last_answer_was_refused_fix_this"])
    assert "Arlo" in result.version.story_text and "3" not in result.version.story_text and words(result.version) <= words(version) - 3


def test_a_text_that_cannot_reach_the_budget_is_an_error_and_nothing_is_saved(db_session, monkeypatch):
    case, master, version = adapted(db_session)
    cut_by(monkeypatch, version, 5000)
    before = db_session.query(StoryVersion).count()
    with pytest.raises(LengthFitError, match="can lose only"):
        asyncio.run(LengthFit(db_session, case.id, Condenser()).fit(db_session, case, master, version, None))
    cut_by(monkeypatch, version, 25)
    with pytest.raises(LengthFitError, match="words more must go|can lose only"):
        asyncio.run(LengthFit(db_session, case.id, Condenser()).fit(db_session, case, master, version, None))
    assert db_session.query(StoryVersion).count() == before


def test_the_last_pass_may_shorten_a_person_turn_only_when_the_setting_allows_it(db_session, monkeypatch):
    case, master, version = adapted(db_session)
    cut_by(monkeypatch, version, 3)
    monkeypatch.setattr(CFG.length_fit, "max_passes", 1)
    gen = Condenser()
    asyncio.run(LengthFit(db_session, case.id, gen).fit(db_session, case, master, version, None))
    assert next(c for c in gen.calls if "B03" in c["beats"])["beats"]["B03"]["2"]["may_change"] is True
    monkeypatch.setattr(CFG.length_fit, "last_resort_turns", False)
    gen = Condenser()
    asyncio.run(LengthFit(db_session, case.id, gen).fit(db_session, case, master, version, None))
    assert next(c for c in gen.calls if "B03" in c["beats"])["beats"]["B03"]["2"]["may_change"] is False


def test_the_dry_run_reports_the_estimate_the_budget_and_the_words_to_cut_without_a_model_call(db_session):
    case, master, version = adapted(db_session)
    plan = LengthFit(db_session, case.id, object()).plan(version, None)
    assert plan["words"] == words(version) and plan["budget_words"] > plan["words"] and plan["words_to_cut"] == 0 and plan["minutes"] == film_length.estimate_film_minutes(version, None)


def test_the_estimate_and_the_budget_use_one_measure(monkeypatch):
    from app.documentary.jobs import estimate_film_minutes

    assert estimate_film_minutes is film_length.estimate_film_minutes
    wpm = ai_config.documentary.wpm("ar")
    paragraphs = 167
    budget = film_length.word_budget("ar", paragraphs, 43.5, 1.8)
    assert budget == int((43.5 - 1.8 - film_length.breath_minutes(paragraphs)) * wpm)
    plan = {"beats": [{"after": {"seconds": 108}}]}                       # 1.8 minutes of planned pauses
    monkeypatch.setattr(film_length, "paragraph_count", lambda version: paragraphs)
    version = StoryVersion(language="ar", story_text=" ".join(["w"] * budget))
    assert film_length.estimate_film_minutes(version, plan) <= 43.5 + 0.1


def test_the_adaptation_tells_the_model_the_word_budget_and_refuses_a_chunk_over_it_with_the_words_to_cut(db_session, monkeypatch):
    case, master, source = english_with_turn(db_session)
    gen = ByBeat(german(source))
    asyncio.run(FilmAdaptation(db_session, case.id, gen).adapt(db_session, case, master, source, "de"))
    budget = gen.calls[0]["words_budget"]
    assert budget["all_beats_together_at_most"] <= budget["whole_film_at_most"] and budget["all_beats_together_at_most"] > 0
    monkeypatch.setattr(CFG.length_fit, "plan_pause_minutes", 1000.0)
    gen = ByBeat(german(source))
    with pytest.raises(AdaptationError, match=r"cut \d+ words or more"):
        asyncio.run(FilmAdaptation(db_session, case.id, gen).adapt(db_session, case, master, source, "de"))
    assert any("at most 0 fit the film" in line for call in gen.calls for line in call.get("your_last_answer_was_refused_fix_this", []))
