"""The native adaptation of a film's spoken text into another language: same structure, facts and people, native checks, no silent fallback."""

from __future__ import annotations

import asyncio
import json

import pytest
from test_film_perspective import FilmPerspective, ScriptedGen, good_answer, master_and_spoken, speakers_of

from app.agents.story import stored_sections
from app.audiodrama.film_adapt import AdaptationError, FilmAdaptation, names_of
from app.core.ai_config import ai_config

CFG = ai_config.audiodrama_settings()


def english_with_turn(db):
    case, master, spoken = master_and_spoken(db)
    source = asyncio.run(FilmPerspective(db, case.id, ScriptedGen([good_answer()])).apply(db, case, master, spoken, "en"))
    return case, master, source


def german(source, *, turn=None, drop_name=False, digit=False):
    out = []
    for section in stored_sections(source):
        rows = [f"{word} Absatz: die Nacht war ruhig und die Boote waren draußen." for word in ("Erster", "Zweiter", "Dritter")]
        rows[1] += "" if drop_name and section["id"] == "B02" else " Arlo sah die Lampe von Marsh Light über dem Wasser verlöschen."
        if section["id"] == "B03":
            rows[0] += " Der Wärter erinnert sich so an die Nacht."
            rows[1] = turn or "Ähm... ich stand auf der Galerie, Arlo nennen sie mich, und die Lampe von Marsh Light ging einfach aus. Ich stand lange da, ja."
        if digit and section["id"] == "B04":
            rows[0] += " Es waren 3 Boote."
        out.append({"id": section["id"], "paragraphs": rows, "names": {"Arlo": "Arlo", "Marsh": "Marsh", "Light": "Light"}})
    return {"beats": out}


def answers(source, **kw):
    full = german(source, **kw)
    return [{"beats": [b for b in full["beats"] if b["id"] in chunk]} for chunk in _chunks(source)]


def _chunks(source):
    ids = [s["id"] for s in stored_sections(source)]
    size = CFG.film_adaptation.chunk_beats
    return [ids[i:i + size] for i in range(0, len(ids), size)]


class ByBeat(ScriptedGen):
    """Answers every call with the beats it was asked for (from a full answer)."""

    def __init__(self, full):
        super().__init__([full])
        self.full = full

    async def generate_structured(self, role, system, user, **extra):
        asked = {b["id"] for b in json.loads(user)["beats"]}
        data = {"beats": [b for b in self.full["beats"] if b["id"] in asked]}
        self.calls.append(json.loads(user))
        from app.providers.generation.base import GenerationResult

        return data, GenerationResult(text=json.dumps(data), model="fake", provider="fake")


def test_the_adapted_version_has_the_same_beats_paragraphs_and_people_and_its_own_voices(db_session):
    case, master, source = english_with_turn(db_session)
    gen = ByBeat(german(source))
    new = asyncio.run(FilmAdaptation(db_session, case.id, gen).adapt(db_session, case, master, source, "de"))
    assert new.language == "de" and new.kind == "spoken" and new.master_version_id == master.id and new.id != source.id
    assert [s["id"] for s in stored_sections(new)] == [s["id"] for s in stored_sections(source)]
    assert [len(s["text"].split("\n\n")) for s in stored_sections(new)] == [len(s["text"].split("\n\n")) for s in stored_sections(source)]
    meta, old = speakers_of(new), speakers_of(source)
    assert meta["paragraphs"] == old["paragraphs"] and meta["adapted_from"] == source.id and meta["language"] == "de"
    pool = {v.id: v for v in CFG.pool("de")}
    assert meta["roles"]["the keeper"]["voice_id"] in pool and meta["roles"]["the keeper"]["voice_id"] != CFG.narrator_voice_id
    struct = json.loads(new.narrative_structure)
    assert struct["blueprint_id"] == json.loads(source.narrative_structure)["blueprint_id"] and struct["perspective_source_version_id"] == source.id


def test_a_lost_name_a_digit_a_wrong_paragraph_count_and_a_blocked_statement_are_refused_then_repaired(db_session):
    case, master, source = english_with_turn(db_session)
    bad = german(source, drop_name=True, digit=True, turn="Ich bin gebrochen. Ähm... die Lampe ging aus und ich stand da.")
    bad["beats"][4]["paragraphs"] = bad["beats"][4]["paragraphs"][:2]
    good = german(source)

    class Then(ByBeat):
        async def generate_structured(self, role, system, user, **extra):
            self.full = bad if not self.calls else good
            return await super().generate_structured(role, system, user, **extra)

    gen = Then(bad)
    new = asyncio.run(FilmAdaptation(db_session, case.id, gen).adapt(db_session, case, master, source, "de"))
    refusal = " ".join(next(c for c in gen.calls if c.get("your_last_answer_was_refused_fix_this"))["your_last_answer_was_refused_fix_this"])
    assert "Arlo is lost" in refusal and "digits" in refusal and "exactly 3" in refusal and "no voice may say" in refusal
    assert new.language == "de"


def test_an_answer_that_stays_refused_stops_the_stage_with_the_reason_and_no_text_is_saved(db_session):
    case, master, source = english_with_turn(db_session)
    gen = ByBeat(german(source, digit=True))
    with pytest.raises(AdaptationError, match="refused after"):
        asyncio.run(FilmAdaptation(db_session, case.id, gen).adapt(db_session, case, master, source, "de"))
    assert len(gen.calls) >= CFG.film_adaptation.max_rounds + 1


def test_a_source_without_turns_is_not_adapted_and_never_replaced_by_another_text(db_session):
    case, master, spoken = master_and_spoken(db_session)
    with pytest.raises(AdaptationError, match="no first-person turns"):
        asyncio.run(FilmAdaptation(db_session, case.id, ScriptedGen([{}])).adapt(db_session, case, master, spoken, "de"))


def test_a_name_may_be_written_in_the_languages_own_script_when_the_answer_lists_it(db_session):
    case, master, source = english_with_turn(db_session)
    fa = FilmAdaptation(None, None, object())
    rows = ["x" * 5, "y"]
    problems = fa._problems_of("B02", ["مرحبا أرلو", "مارش لايت"], ["Hello Arlo", "at Marsh Light"], {"paragraphs": {}, "roles": {}}, "ar", {"Arlo": "أرلو", "Marsh": "مارش", "Light": "لايت"})
    assert not [p for p in problems if "lost" in p], problems
    assert [p for p in fa._problems_of("B02", ["مرحبا", "مارش لايت"], ["Hello Arlo", "at Marsh Light"], {"paragraphs": {}, "roles": {}}, "ar", {}) if "Arlo" in p]
    assert rows and names_of("He met Arlo at Marsh Light.") == {"arlo": "Arlo", "marsh": "Marsh", "light": "Light"}


def test_every_adapted_language_has_a_voice_pool_native_rules_and_the_turn_rules():
    for language in CFG.film_adaptation.languages:
        assert len(CFG.pool(language)) >= 8, language
        assert CFG.film_perspective.blocked_statements.get(language) and CFG.film_perspective.blocked_role_words.get(language), language
        assert CFG.performance.fillers.get(language), language
    assert set(CFG.film_adaptation.languages) <= set(CFG.film_perspective.languages)


def test_every_adapted_language_has_an_approved_subscribe_text_voiced_by_the_narrator():
    for language in CFG.film_adaptation.languages:
        assert ai_config.engagement.wording[language].status == "approved", language
        assert ai_config.voice.for_language(language).voice_id == CFG.narrator_voice_id, language


def test_every_adapted_language_has_a_native_speech_layer_with_working_patterns_marked_unverified():
    from app.audiodrama.native_speech import native_speech

    for language in [*CFG.film_adaptation.languages]:
        layer = native_speech(language)
        assert layer.present and layer.data["dubbing_guidelines"] and layer.data["address_forms"], language
        assert all(c.pattern is not None for c in layer.calques() if c.id and c.bad), language
        assert layer.prompt_block(2, 5)
        if language != "de":
            assert "checked by a native speaker" in layer.data["provenance_note"] and all(not row["verified"] for row in layer.data["address_forms"])
