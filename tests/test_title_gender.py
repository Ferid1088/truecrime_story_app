"""The title that names a speaker agrees with the speaker's gender in every language (owner order 2026-12-10): on screen (speaker label) and in the role titles the adaptation writes."""

from __future__ import annotations

import pytest

from app.audiodrama.title_gender import TitleGender
from app.core.ai_config import ai_config
from app.documentary.speaker_labels import Labeller

LANGUAGES = ("de", "es", "it", "fr", "pt", "ar", "tr")


def label(language: str, role: str, kind: str, standing: str, gender: str) -> str:
    return Labeller(language, [], {role: {"filler_class": kind, "standing": standing, "gender": gender}}).label(role, 9)


@pytest.mark.parametrize(("language", "role", "kind", "standing", "female", "male"), [
    ("de", "die Rechtsmedizinerin, die Sarahs Leichnam untersucht hatte", "pathologist", "specialist", "Rechtsmedizinerin", "Rechtsmediziner"),
    ("de", "der Kommissar, der die Nachrichten las", "officer", "investigator", "Kommissarin", "Kommissar"),
    ("de", "einer der Arbeiter, die ihren Rumpf fanden", "witness", "finder", "Arbeiterin", "Arbeiter"),
    ("es", "la patóloga que examinó su cuerpo", "pathologist", "specialist", "Médica forense", "Médico forense"),
    ("es", "el trabajador que encontró su torso", "witness", "finder", "Trabajadora", "Trabajador"),
    ("it", "l'operaio che trovò il torso", "witness", "finder", "Operaia", "Operaio"),
    ("it", "il poliziotto che perquisì la casa", "officer", "investigator", "Agente di polizia", "Agente di polizia"),
    ("fr", "le policier qui a fouillé l’appartement", "officer", "investigator", "Policière", "Policier"),
    ("fr", "l’ouvrier qui a trouvé son torse", "witness", "finder", "Ouvrière", "Ouvrier"),
    ("pt", "a médica legista que examinou o corpo dela", "pathologist", "specialist", "Médica legista", "Médico legista"),
    ("pt", "o trabalhador que encontrou o torso dela", "witness", "finder", "Trabalhadora", "Trabalhador"),
    ("ar", "الطبيب الشرعي الذي فحص جثتها", "pathologist", "specialist", "طبيبة شرعية", "طبيب شرعي"),
    ("ar", "عامل عثر على جذعها", "witness", "finder", "عاملة", "عامل"),
    ("tr", "cesedi inceleyen patolog", "pathologist", "specialist", "Adli tıp uzmanı", "Adli tıp uzmanı"),
])
def test_the_label_of_a_speaker_agrees_with_the_speakers_gender_in_every_language(language, role, kind, standing, female, male):
    assert label(language, role, kind, standing, "female") == female
    assert label(language, role, kind, standing, "male") == male


def test_a_woman_pathologist_in_german_is_labelled_rechtsmedizinerin_and_a_woman_passer_by_passante():
    assert label("de", "die Rechtsmedizinerin, die Sarahs Leichnam untersucht hatte", "pathologist", "specialist", "female") == "Rechtsmedizinerin"
    assert label("de", "die Frau mit dem Hund", "witness", "finder", "female") == "Passantin, die die Überreste fand"
    assert label("fr", "la femme avec le chien", "witness", "finder", "female") == "Passante qui a trouvé les restes"


def test_the_title_of_a_relation_and_of_a_judge_without_an_honorific_agree_with_the_gender():
    assert label("de", "ihre Freundin", "family", "family", "female") == "Freundin des Opfers"
    assert label("de", "ihr Freund", "family", "family", "male") == "Freund des Opfers"
    assert label("pt", "a amiga dela", "family", "family", "female") == "Amiga da vítima"
    assert label("fr", "son ami", "family", "family", "female") == "Amie de la victime"
    assert label("de", "der Richter", "judge", "judge", "female") == "Richterin"


def test_a_person_of_unknown_gender_keeps_the_configured_form():
    assert label("de", "die Rechtsmedizinerin", "pathologist", "specialist", "") == "Rechtsmediziner"


@pytest.mark.parametrize(("language", "title", "gender", "wrong"), [
    ("de", "der Rechtsmediziner, der sie untersuchte", "female", ["der", "Rechtsmediziner"]),
    ("de", "einer der Arbeiter, die ihren Rumpf fanden", "female", ["einer", "Arbeiter"]),
    ("de", "die Rechtsmedizinerin, die sie untersuchte", "female", []),
    ("pt", "o agente que revistou o apartamento", "female", ["o"]),
    ("pt", "a agente que revistou o apartamento", "female", []),
    ("es", "el médico forense", "female", ["el", "médico forense"]),
    ("es", "la médica forense", "female", []),
    ("fr", "le policier qui a fouillé", "female", ["le", "policier"]),
    ("fr", "la policière qui a fouillé", "female", []),
    ("it", "il poliziotto che entrò", "female", ["il", "poliziotto"]),
    ("ar", "الطبيب الشرعي الذي فحص الجثة", "female", ["الطبيب"]),
    ("ar", "الطبيبة الشرعية التي فحصت الجثة", "female", []),
    ("de", "die Rechtsmedizinerin", "male", ["die", "Rechtsmedizinerin"]),
    ("tr", "cesedi inceleyen patolog", "female", []),
    ("tr", "köpekle yürüyen adam", "female", ["adam"]),
    ("de", "der Rechtsmediziner", "", []),
])
def test_a_title_of_the_other_gender_is_found_in_every_language(language, title, gender, wrong):
    assert TitleGender(ai_config.audiodrama_settings().film_perspective.speaker_labels.languages[language]).conflicts(title, gender) == wrong


def test_every_inflecting_language_has_a_table_and_every_german_label_has_its_feminine_form():
    cfg = ai_config.audiodrama_settings().film_perspective.speaker_labels
    for language in ("de", "es", "it", "fr", "pt", "ar"):
        assert cfg.languages[language].gendered_titles, language
    words = cfg.languages["de"]
    gender = TitleGender(words)
    for kind in words.kinds:
        assert gender.agree(kind.label, "female") != kind.label, kind.label
    for language in LANGUAGES:          # a feminine label never carries a masculine form
        words = cfg.languages[language]
        for kind in words.kinds:
            assert TitleGender(words).conflicts(TitleGender(words).agree(kind.label, "female"), "female") == [], (language, kind.label)


def test_the_descriptor_of_a_shared_title_agrees_with_the_gender_too():
    people = {"l’inspecteur qui a lu les messages": {"filler_class": "officer", "standing": "investigator", "gender": "female"},
              "l’inspecteur qui a étudié les enregistrements": {"filler_class": "officer", "standing": "investigator", "gender": "female"}}
    out = Labeller("fr", [], people).titles(list(people), 9)
    assert out["l’inspecteur qui a lu les messages"]== "Enquêtrice, qui a lu les messages" and out["l’inspecteur qui a étudié les enregistrements"].startswith("Enquêtrice, qui a étudié")          # the title is feminine and the descriptor no longer repeats it
