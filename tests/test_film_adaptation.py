"""The native adaptation of a film's spoken text into another language: same structure, facts and people, native checks, no silent fallback."""

from __future__ import annotations

import asyncio
import json
import math

import pytest
from test_film_perspective import (
    FilmPerspective,
    ScriptedGen,
    cast_answer,
    good_answer,
    lenient,
    master_and_spoken,
    speakers_of,
)

from app.agents.story import stored_sections
from app.audiodrama.film_adapt import AdaptationError, FilmAdaptation, names_of
from app.core.ai_config import ai_config

CFG = ai_config.audiodrama_settings()


def english_with_turn(db):
    case, master, spoken = master_and_spoken(db)
    source = asyncio.run(lenient(FilmPerspective(db, case.id, ScriptedGen([cast_answer(), good_answer()])), target_share=0.05, min_share=0.05).apply(db, case, master, spoken, "en"))
    return case, master, source


def german(source, *, turn=None, drop_name=False, digit=False):
    out = []
    for section in stored_sections(source):
        rows = [f"{word} Absatz: die Nacht war ruhig und die Boote waren draußen." for word in ("Erster", "Zweiter", "Dritter")]
        rows[1] += "" if drop_name and section["id"] == "B02" else " Arlo sah die Lampe von Marsh Light über dem Wasser verlöschen."
        if section["id"] == "B03":
            rows[0] += " Der Wärter erinnert sich so an die Nacht."
            rows[2] = "Die Nacht war ruhig und die Boote waren draußen, und ich zählte sie, jedes einzelne, bis die Lampe wieder dunkel wurde."
            rows[1] = turn or "Ähm... ich stand auf der Galerie, Arlo nennen sie mich, und die Lampe von Marsh Light ging einfach über dem Wasser aus. Ich stand lange da, ja, und sah hinaus auf die ruhige Nacht und die Boote."
        if digit and section["id"] == "B04":
            rows[0] += " Es waren 3 Boote."
        out.append({"id": section["id"], "paragraphs": rows, "names": {"Arlo": "Arlo", "Marsh": "Marsh", "Light": "Light"}})
    return {"beats": out, "roles": {"the keeper": {"title": "der Wärter", "who": "Der Mann, der das Licht betreute und es erlöschen sah."}}}


def answers(source, **kw):
    full = german(source, **kw)
    return [{"beats": [b for b in full["beats"] if b["id"] in chunk]} for chunk in _chunks(source)]


def _chunks(source):
    ids = [s["id"] for s in stored_sections(source)]
    size = CFG.film_adaptation.chunk_beats
    return [ids[i:i + size] for i in range(0, len(ids), size)]


class ByBeat(ScriptedGen):
    """Answers every call with the beats it was asked for (from a full answer)."""

    def __init__(self, full, review=None):
        super().__init__([full])
        self.full, self.review = full, review or []

    async def generate_structured(self, role, system, user, **extra):
        from app.providers.generation.base import GenerationResult

        if json.loads(user).get("gender_review"):          # the gender review shares the model role of the grammar review
            self.calls.append(json.loads(user))
            data = {"issues": self.review.pop(0) if self.review else []}
            return data, GenerationResult(text=json.dumps(data), model="fake", provider="fake")
        if role == "grammar_reviewer":                  # the gate's own call: a clean text (the gate has its own tests)
            return {"findings": []}, GenerationResult(text="{}", model="fake", provider="fake")
        asked = {b["id"] for b in json.loads(user)["beats"]}
        data = {"beats": [b for b in self.full["beats"] if b["id"] in asked], "roles": self.full.get("roles", {})}
        self.calls.append(json.loads(user))
        return data, GenerationResult(text=json.dumps(data), model="fake", provider="fake")


def test_the_adapted_version_has_the_same_beats_paragraphs_and_people_and_its_own_voices(db_session):
    case, master, source = english_with_turn(db_session)
    gen = ByBeat(german(source))
    new = asyncio.run(FilmAdaptation(db_session, case.id, gen).adapt(db_session, case, master, source, "de"))
    assert new.language == "de" and new.kind == "spoken" and new.master_version_id == master.id and new.id != source.id
    assert [s["id"] for s in stored_sections(new)] == [s["id"] for s in stored_sections(source)]
    counts = lambda v: [len(s["text"].split("\n\n")) for s in stored_sections(v)]           # noqa: E731
    assert counts(new)[0] == counts(source)[0] + 1 and counts(new)[1:] == counts(source)[1:]          # the source had no disclosure: the program put it in as a paragraph of its own
    meta, old = speakers_of(new), speakers_of(source)
    assert meta["paragraphs"] == {sid: {n: "der Wärter" for n in rows} for sid, rows in old["paragraphs"].items()} and meta["adapted_from"] == source.id and meta["language"] == "de"
    pool = {v.id: v for v in CFG.pool("de")}
    assert "the keeper" not in meta["roles"] and meta["roles"]["der Wärter"]["who"].startswith("Der Mann")           # no English role key or description is left for the performer
    assert meta["roles"]["der Wärter"]["voice_id"] in pool and meta["roles"]["der Wärter"]["voice_id"] != CFG.narrator_voice_id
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
    assert rows and names_of("He met Arlo at Marsh Light.") == {"arlo": "Arlo", "marsh light": "Marsh Light"}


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


def test_an_english_word_a_latin_letter_in_arabic_and_a_register_slip_are_refused_in_code():
    fa = FilmAdaptation(None, None, object())
    meta = {"paragraphs": {"B02": {"2": "o policial"}}, "roles": {"o policial": {"filler_class": "officer", "hesitation": 0.1}}}
    source = ["Hello there.", "I was already looking into a killing. Her name was not public.", "Then it ended."]
    es = fa._problems_of("B02", ["Hola a todos aquí.", "Yo ya investigaba un asesinato. Su nombre, Her, no era público.", "Luego terminó."], source, meta, "es", {})
    assert any("English words left" in p and "her" in p for p in es), es
    assert not [p for p in fa._problems_of("B02", ["Hola a todos aquí.", "Yo ya investigaba un asesinato. Su nombre, Her, no era público.", "Luego terminó."], source, meta, "es", {"Her": "Her"}) if "English words" in p]
    ar = fa._problems_of("B02", ["مرحبا بكم هنا.", "كنت أحقق في جريمة. اسمها Sarah لم يكن معروفا.", "ثم انتهى."], source, meta, "ar", {})
    assert any("English words left" in p and "Sarah" in p for p in ar), ar
    pt = fa._problems_of("B02", ["Olá a todos aqui.", "Eu tava investigando um assassinato. O nome dela não era público.", "Depois acabou."], source, meta, "pt", {})
    assert any("officer: the spoken forms tava" in p for p in pt), pt
    narrator_pt = fa._problems_of("B02", ["Ele tava lá o tempo todo.", "Eu investigava um assassinato. O nome dela não era público.", "Depois acabou."], source, meta, "pt", {})
    assert any("narrator: the spoken forms tava" in p for p in narrator_pt), narrator_pt


def test_a_person_needs_a_title_and_a_line_in_the_language_and_no_english_reaches_the_performer(db_session):
    case, master, source = english_with_turn(db_session)
    fa = FilmAdaptation(db_session, case.id, object())
    fa.titles = {}
    meta = speakers_of(source)
    assert any("give the person" in p for p in fa._titles_of("B03", {"beats": []}, meta, "de"))
    assert any("English words" in p for p in fa._titles_of("B03", {"roles": {"the keeper": {"title": "the keeper", "who": "who was there with her"}}}, meta, "de"))
    assert not fa._titles_of("B03", {"roles": {"the keeper": {"title": "der Wärter", "who": "Der Mann am Licht."}}}, meta, "de") and fa.titles["the keeper"]["title"] == "der Wärter"


def test_an_adapted_language_waits_for_the_source_branch_and_a_missing_source_is_an_error_not_another_text():
    from app.audiodrama.film_adapt import adaptation_source, uses_adaptation

    assert uses_adaptation("de") and not uses_adaptation("en") and not uses_adaptation("fa")
    off = CFG.model_copy(update={"film_adaptation": CFG.film_adaptation.model_copy(update={"enabled": False})})
    assert not uses_adaptation("de", off)

    async def scenario():
        spoken, done = {}, asyncio.Event()
        task = asyncio.ensure_future(adaptation_source(["en", "de"], spoken, done, lambda code: "NEWEST"))
        await asyncio.sleep(0.05)
        assert not task.done()                      # the job makes English too: German waits for that branch
        spoken["en"] = "THE JOBS ENGLISH"
        done.set()
        assert await task == "THE JOBS ENGLISH"
        assert await adaptation_source(["de"], {}, asyncio.Event(), lambda code: "NEWEST") == "NEWEST"          # a job of other languages only: the newest English spoken version of the film
        with pytest.raises(AdaptationError, match="no en spoken version"):
            await adaptation_source(["de"], {}, asyncio.Event(), lambda code: None)
        done2 = asyncio.Event()
        done2.set()
        with pytest.raises(AdaptationError, match="no en spoken version"):
            await adaptation_source(["en", "de"], {}, done2, lambda code: None)                # the English branch failed: no silent own text

    asyncio.run(scenario())


def test_the_language_film_job_routes_through_the_adaptation_helpers():
    import inspect

    from app.documentary import jobs

    source = inspect.getsource(jobs.DocumentaryPipeline.run)
    assert "uses_adaptation(lang)" in source and "adaptation_source(langs, spoken, source_done" in source and "source_done.set()" in source and "adapt_spoken if adapted else make_spoken" in source


def test_an_english_form_of_address_left_in_an_adapted_judge_turn_is_a_problem(db_session):
    adapter = FilmAdaptation(db_session, 1, ScriptedGen([{}]))
    adapter.beat_acts, adapter.culprits = {}, {}
    meta = {"paragraphs": {"B01": {"1": "the judge"}}, "roles": {"the judge": {"filler_class": "judge", "gender": "female", "hesitation": 0.3}}}
    why = adapter._problems_of("B01", ["Ich bin Richterin Mrs Justice Cutts."], ["I am Mrs Justice Cutts."], meta, "de", {})
    assert any("form of address" in w for w in why)


def test_the_model_is_told_the_word_budget_and_the_hesitation_rule_and_gets_its_refused_answer_back(db_session):
    case, master, source = english_with_turn(db_session)
    bad = german(source, digit=True)
    good = german(source)

    class Then(ByBeat):
        async def generate_structured(self, role, system, user, **extra):
            self.full = bad if not self.calls else good
            return await super().generate_structured(role, system, user, **extra)

    gen = Then(bad)
    asyncio.run(FilmAdaptation(db_session, case.id, gen).adapt(db_session, case, master, source, "de"))
    first, retry = gen.calls[0], next(c for c in gen.calls if c.get("your_last_answer_was_refused_fix_this"))
    rules = CFG.film_adaptation
    beat = first["beats"][0]
    words = [len(p.split()) for p in stored_paragraphs(source, beat["id"])]
    assert [beat["words_allowed"][str(i)] for i in range(1, len(words) + 1)] == [[math.ceil(w * rules.min_length_ratio), math.floor(w * rules.max_length_ratio)] for w in words]
    assert "hesitation_sound_required_in_turns_of_at_least_words" in beat
    turns = next(b["turns"] for b in first["beats"] if b["turns"])
    assert all("gender" in t for t in turns.values()) and {t["gender"] for t in turns.values()} <= {"male", "female", None}
    assert retry["your_last_answer_for_these_beats"]["B04"]["paragraphs"] == bad["beats"][3]["paragraphs"]


def stored_paragraphs(source, beat):
    from app.agents.story import _paragraphs

    return _paragraphs(next(s["text"] for s in stored_sections(source) if s["id"] == beat))


_NOBODY = {"paragraphs": {}, "roles": {}}


def _lost(fa, rows, source, language, written):
    return [p for p in fa._problems_of("B02", rows, source, _NOBODY, language, written) if "lost" in p]


def test_a_name_of_several_words_listed_under_its_whole_spelling_is_kept_in_another_script(db_session):
    fa = FilmAdaptation(None, None, object())
    source = ["It was found in New Addington.", "The body lay in Rowdown Fields."]
    assert names_of(" ".join(source)) == {"new addington": "New Addington", "rowdown fields": "Rowdown Fields"}
    rows = ["وُجد في نيو أدينغتون.", "كانت الجثة في روداون فيلدز."]
    assert not _lost(fa, rows, source, "ar", {"New Addington": "نيو أدينغتون", "Rowdown Fields": "روداون فيلدز"})
    lost = _lost(fa, rows, source, "ar", {"Rowdown Fields": "روداون فيلدز"})
    assert any("New Addington is lost" in p and "key «New Addington»" in p for p in lost), lost


def test_a_translated_name_of_several_words_is_kept_when_the_answer_lists_it(db_session):
    fa = FilmAdaptation(None, None, object())
    source = ["Sansom went before Bromley Magistrates’ Court on the day before Christmas."]
    rows = ["Sansom si presentò al tribunale di Bromley alla vigilia di Natale."]
    assert _lost(fa, rows, source, "it", {})
    assert not _lost(fa, rows, source, "it", {"Bromley Magistrates’ Court": "tribunale di Bromley", "Christmas": "Natale"})


def test_a_word_that_is_english_and_a_real_word_of_the_language_is_not_an_unadapted_word(db_session):
    fa = FilmAdaptation(None, None, object())
    english = lambda language: fa._english("Her gün erken kalkardı, her zaman", language)
    assert english("tr") == [] and english("de") == []
    assert english("fr") == ["her"]


def test_a_repeated_word_is_named_with_its_paragraph_in_the_refusal(db_session):
    fa = FilmAdaptation(None, None, object())
    meta = {"paragraphs": {"B02": {"1": "r"}}, "roles": {"r": {"filler_class": "witness", "hesitation": 0.0}}}
    why = fa._problems_of("B02", ["Elle riait. Elle avait peur. Elle avait froid. Elle avait faim. Elle avait mal."], ["She laughed. She was afraid. She was cold. She was hungry. She hurt."], meta, "fr", {})
    assert any(p.startswith("paragraph 1: r says 'elle'") for p in why), why


def test_the_model_is_told_the_repetition_limits_it_is_checked_against(db_session):
    case, master, source = english_with_turn(db_session)
    gen = ByBeat(german(source))
    asyncio.run(FilmAdaptation(db_session, case.id, gen).adapt(db_session, case, master, source, "de"))
    craft = CFG.dialogue.craft
    assert gen.calls[0]["repeat_limits_per_paragraph"] == {"same_word_at_most": craft.max_word_in_scene, "same_two_words_at_most": craft.max_phrase_in_scene, "words_of_at_least_letters": craft.repeat_min_letters}


def test_the_adaptation_refuses_a_role_title_of_the_wrong_gender_and_tells_the_model_the_gender(db_session):
    case, master, source = english_with_turn(db_session)
    fa = FilmAdaptation(db_session, case.id, object())
    fa.titles = {}
    meta = speakers_of(source)
    meta["roles"]["the keeper"]["gender"] = "female"
    why = fa._titles_of("B03", {"roles": {"the keeper": {"title": "der Wärter", "who": "Die Frau, die das Licht betreute."}}}, meta, "de")
    assert any("other gender" in p and "der" in p for p in why) and "the keeper" not in fa.titles
    assert not fa._titles_of("B03", {"roles": {"the keeper": {"title": "die Wärterin", "who": "Die Frau, die das Licht betreute."}}}, meta, "de")
    assert fa.titles["the keeper"]["title"] == "die Wärterin"


def test_a_sentence_start_after_a_closing_quote_is_not_a_name():
    source = ["Then Sansom said, “we are not evil. We done the world a service…”", "The documented account also names Watts. “Not me,” she said. The court heard Cutts."]
    assert names_of(" ".join(source)) == {"sansom": "Sansom", "watts": "Watts", "cutts": "Cutts"}
    assert names_of("He said “stop.” The court agreed.") == {}


def test_a_name_behind_an_attached_arabic_prefix_is_found(db_session):
    fa = FilmAdaptation(None, None, object())
    source = ["We looked for who could reach New Addington and Mitcham."]
    rows = ["كنت أبحث عمّن يصل إلى نيو أدينغتون وميتشام."]
    names = {"New Addington": "نيو أدينغتون", "Mitcham": "ميتشام"}
    assert not _lost(fa, rows, source, "ar", names)
    assert any("Mitcham is lost" in p for p in _lost(fa, rows, source, "ar", {"New Addington": "نيو أدينغتون"}))
    assert any("Mitcham is lost" in p for p in _lost(fa, rows, source, "tr", names))


def test_a_name_listed_with_a_spelling_the_text_lacks_is_refused_with_that_spelling(db_session):
    fa = FilmAdaptation(None, None, object())
    source = ["Now we had found something too, here in south London."]
    rows = ["Ahora también habíamos encontrado algo, aquí en el sur de Londres."]
    refusal = _lost(fa, rows, source, "es", {"London": "London"})
    assert refusal and "lists it as «London»" in refusal[0]
    assert "key «London»" in _lost(fa, rows, source, "es", {})[0]
    assert not _lost(fa, rows, source, "es", {"London": "Londres"})
    assert fa._names_to_list(source) == ["London"]


def test_a_name_behind_an_elided_article_is_found(db_session):
    fa = FilmAdaptation(None, None, object())
    source = ["The Evening Standard wrote that Sarah was forty-eight."]
    for language, rows in (("it", ["L'Evening Standard scriveva che Sarah aveva quarantotto anni."]), ("fr", ["L’Evening Standard écrivait que Sarah avait quarante-huit ans."])):
        assert not _lost(fa, rows, source, language, {"Evening Standard": "Evening Standard", "Sarah": "Sarah"})
        assert any("Evening Standard is lost" in p for p in _lost(fa, ["Il giornale scriveva che Sarah aveva quarantotto anni."], source, language, {"Sarah": "Sarah"}))


def test_a_name_with_a_german_possessive_ending_is_found(db_session):
    fa = FilmAdaptation(None, None, object())
    source = ["They left parts of Sarah in the bags."]
    assert not _lost(fa, ["Sie ließen Teile von Sarahs Körper in den Taschen."], source, "de", {"Sarah": "Sarah"})
    assert _lost(fa, ["Sie ließen Teile von Annas Körper in den Taschen."], source, "de", {"Sarah": "Sarah"})

def female_keeper(db, source):
    struct = json.loads(source.narrative_structure)
    struct["perspective"]["roles"]["the keeper"]["gender"] = "female"
    source.narrative_structure = json.dumps(struct)
    db.commit()


def female_german(source, *, turn=None, intro=None, title="die Wärterin"):
    full = german(source, turn=turn)
    full["roles"] = {"the keeper": {"title": title, "who": "Die Frau, die das Licht betreute und es erlöschen sah."}}
    if intro:
        next(b for b in full["beats"] if b["id"] == "B03")["paragraphs"][0] = intro
    return full


class Repairs(ByBeat):
    """A first answer that is wrong, then the repaired one; the gender review answers from a list."""

    def __init__(self, wrong, right, review=None):
        super().__init__(wrong, review)
        self.wrong, self.right = wrong, right

    async def generate_structured(self, role, system, user, **extra):
        if not json.loads(user).get("gender_review"):
            self.full = self.right if any(c.get("your_last_answer_was_refused_fix_this") for c in self.calls) else self.wrong
        return await super().generate_structured(role, system, user, **extra)


def refusals_of(gen):
    return " ".join(w for c in gen.calls for w in c.get("your_last_answer_was_refused_fix_this", []))


KEEPER_TURN = "Ähm... ich war {noun}, Arlo nennen sie mich, und die Lampe von Marsh Light ging einfach über dem Wasser aus. Ich stand lange da, ja, und sah hinaus auf die ruhige Nacht und die Boote."


def test_a_woman_who_says_ich_war_zeuge_is_refused_with_the_word_named_then_repaired(db_session):
    case, master, source = english_with_turn(db_session)
    female_keeper(db_session, source)
    gen = Repairs(female_german(source, turn=KEEPER_TURN.format(noun="Zeuge")), female_german(source, turn=KEEPER_TURN.format(noun="Zeugin")))
    new = asyncio.run(FilmAdaptation(db_session, case.id, gen).adapt(db_session, case, master, source, "de"))
    assert "«zeuge» (write «Zeugin»)" in refusals_of(gen) and "paragraph 2" in refusals_of(gen)
    assert "Zeugin" in new.story_text and "Zeuge," not in new.story_text


def test_a_man_who_says_a_feminine_form_is_refused(db_session):
    case, master, source = english_with_turn(db_session)
    gen = Repairs(german(source, turn=KEEPER_TURN.format(noun="Zeugin")), german(source))
    asyncio.run(FilmAdaptation(db_session, case.id, gen).adapt(db_session, case, master, source, "de"))
    assert "«zeugin» (write «Zeuge»)" in refusals_of(gen)


def test_the_narrator_who_introduces_a_woman_with_the_masculine_noun_is_refused(db_session):
    case, master, source = english_with_turn(db_session)
    female_keeper(db_session, source)
    wrong = female_german(source, title="die Polizistin", intro="Erster Absatz: die Nacht war ruhig und die Boote waren draußen. Der Polizist erinnert sich so an die Nacht.")
    right = female_german(source, title="die Polizistin", intro="Erster Absatz: die Nacht war ruhig und die Boote waren draußen. Die Polizistin erinnert sich so an die Nacht.")
    gen = Repairs(wrong, right)
    asyncio.run(FilmAdaptation(db_session, case.id, gen).adapt(db_session, case, master, source, "de"))
    assert "the narrator introduces «die Polizistin» (female) with «polizist» (write «Polizistin»)" in refusals_of(gen) and "paragraph 1" in refusals_of(gen)


def test_the_gender_review_names_a_word_and_its_answer_goes_back_to_the_model(db_session):
    case, master, source = english_with_turn(db_session)
    female_keeper(db_session, source)
    full = female_german(source)
    gen = Repairs(full, full, review=[[{"beat": "B03", "paragraph": 1, "word": "sein", "should_be": "ihr", "why": "keeper, female"}]])
    asyncio.run(FilmAdaptation(db_session, case.id, gen).adapt(db_session, case, master, source, "de"))
    assert "B03: paragraph 1: gender disagreement «sein», write «ihr»" in refusals_of(gen)
    reviews = [c for c in gen.calls if c.get("gender_review")]
    first = next(b for b in reviews[0]["beats"] if b["id"] == "B03")["paragraphs"]
    assert len(reviews) >= 2 and first["2"]["speaker_gender"] == "female" and first["1"]["speaker"] == "narrator"


def test_a_gender_review_that_gives_no_list_stops_the_stage(db_session):
    case, master, source = english_with_turn(db_session)

    class NoList(ByBeat):
        async def generate_structured(self, role, system, user, **extra):
            if json.loads(user).get("gender_review"):
                from app.providers.generation.base import GenerationResult

                return {"oops": 1}, GenerationResult(text="{}", model="fake", provider="fake")
            return await super().generate_structured(role, system, user, **extra)

    with pytest.raises(AdaptationError, match="did not answer with a list of issues"):
        asyncio.run(FilmAdaptation(db_session, case.id, NoList(german(source))).adapt(db_session, case, master, source, "de"))


def test_the_model_is_told_the_gender_rules_of_the_language(db_session):
    case, master, source = english_with_turn(db_session)
    gen = ByBeat(german(source))
    asyncio.run(FilmAdaptation(db_session, case.id, gen).adapt(db_session, case, master, source, "de"))
    assert gen.calls[0]["gender_agreement"] == CFG.film_adaptation.gender_agreement["de"].note


def test_a_name_written_like_another_listed_word_is_refused_with_the_word_named(db_session):
    fa = FilmAdaptation(None, None, object())
    fa.written_names = {"May": "مايو"}
    problems = fa._problems_of("B02", ["سارة مايو"], ["Sarah Mayhew"], {"paragraphs": {}, "roles": {}}, "ar", {"Sarah Mayhew": "سارة مايو"})
    assert [p for p in problems if "Sarah Mayhew is written like the different word «May»" in p], problems
    assert not [p for p in fa._problems_of("B02", ["سارة مايهيو"], ["Sarah Mayhew"], {"paragraphs": {}, "roles": {}}, "ar", {"Sarah Mayhew": "سارة مايهيو"}) if "written like" in p]
