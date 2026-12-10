"""The deterministic gender check of a spoken text (owner order 2026-12-10): a speaker's first-person forms and role nouns, and the words about a person's own role, agree with the person's gender, in every adapted language."""

from __future__ import annotations

import pytest

from app.audiodrama.text_gender import TextGender
from app.core.ai_config import ai_config

CFG = ai_config.audiodrama_settings()


def wrong(language, text, gender):
    return [(w.word, w.should_be) for w in TextGender(language, CFG).first_person(text, gender)]


@pytest.mark.parametrize("language,text,expected", [
    ("fr", "Ce soir-là, je suis resté seul dans la cuisine.", [("resté", "restée"), ("seul", "seule")]),
    ("fr", "Je suis allé voir, j’étais sûr de moi.", [("allé", "allée"), ("sûr", "sûre")]),
    ("es", "Estoy cansado y me quedé solo con ella, estaba seguro.", [("cansado", "cansada"), ("seguro", "segura")]),
    ("it", "Sono stato io a chiamare, ero sicuro di me.", [("stato", "stata"), ("sicuro", "sicura")]),
    ("pt", "Fiquei sozinho em casa e disse: obrigado.", [("sozinho", "sozinha"), ("obrigado", "obrigada")]),
    ("de", "Ich war Zeuge und als Polizist habe ich es gesehen.", [("zeuge", "Zeugin"), ("polizist", "Polizistin")]),
    ("ar", "أنا متعب وكنت وحيد في البيت.", [("متعب", "متعبة"), ("وحيد", "وحيدة")]),
])
def test_a_woman_who_says_a_masculine_first_person_form_is_found_with_the_word_named(language, text, expected):
    assert sorted(wrong(language, text, "female")) == sorted(expected)


@pytest.mark.parametrize("language,text", [
    ("fr", "Je suis restée seule dans la cuisine, j’étais sûre de moi."),
    ("es", "Estoy cansada y me quedé sola con él, estaba segura."),
    ("it", "Sono stata io a chiamare, ero sicura di me."),
    ("pt", "Fiquei sozinha em casa e disse: obrigada."),
    ("de", "Ich war Zeugin und als Polizistin habe ich es gesehen."),
    ("ar", "أنا متعبة وكنت وحيدة في البيت."),
    ("tr", "Yalnız kaldım ve çok yorgundum."),
])
def test_the_agreeing_forms_of_a_woman_are_not_flagged(language, text):
    assert wrong(language, text, "female") == []


@pytest.mark.parametrize("language,text,expected", [
    ("fr", "Je suis restée seule.", [("restée", "resté"), ("seule", "seul")]),
    ("es", "Estaba cansada.", [("cansada", "cansado")]),
    ("pt", "Obrigada, fiquei sozinha.", [("obrigada", "obrigado"), ("sozinha", "sozinho")]),
    ("de", "Ich war Zeugin.", [("zeugin", "Zeuge")]),
])
def test_a_man_who_says_a_feminine_form_is_found(language, text, expected):
    assert sorted(wrong(language, text, "male")) == sorted(expected)


def test_a_form_far_from_the_first_person_marker_or_behind_a_full_stop_is_not_the_speakers():
    assert wrong("fr", "Je suis là. Le chien resté dehors, seul.", "female") == []
    assert wrong("es", "Estaba en la sala con un hombre muy cansado.", "female") == []


def test_the_narrator_naming_the_persons_own_role_in_the_other_gender_is_found():
    de = TextGender("de", CFG)
    assert [str(w) for w in de.about_person("Dann sprach der Polizist, der die Wohnung durchsucht hatte.", "die Polizistin, die die Wohnung durchsuchte", "female")] == ["«polizist» (write «Polizistin»)"]
    assert de.about_person("Dann sprach die Polizistin.", "die Polizistin, die die Wohnung durchsuchte", "female") == []
    assert de.about_person("Dann sprach die Polizistin.", "der Polizist, der die Wohnung durchsuchte", "male") != []


def test_every_adapted_language_has_gender_rules_and_a_language_with_gender_has_markers():
    for language in CFG.film_adaptation.languages:
        rules = CFG.film_adaptation.gender_agreement[language]
        assert rules.note
        if language != "tr":
            assert rules.markers
    assert not CFG.film_adaptation.gender_agreement["tr"].forms


def test_the_german_role_nouns_the_owner_named_are_in_the_table():
    de = TextGender("de", CFG)
    for male in ("Polizist", "Beamter", "Kommissar", "Zeuge", "Nachbar", "Arbeiter", "Richter", "Rechtsmediziner", "Ermittler", "Passant", "Angeklagter", "Freund"):
        assert male.lower() in de.forms["female"], male


def test_a_german_plural_group_noun_is_no_person_of_the_other_gender_but_a_single_one_is():
    de = TextGender("de", CFG)
    title = "die Arbeiterin, die ihren Rumpf fand"
    assert de.about_person("Die Arbeiter fanden den Rumpf, viele Arbeiter blieben stehen.", title, "female") == []
    assert [str(w) for w in de.about_person("Dann sprach der Arbeiter, er war erschüttert.", title, "female")] == ["«arbeiter» (write «Arbeiterin»)"]
