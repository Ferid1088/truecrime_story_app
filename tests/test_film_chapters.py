"""The chapter list of every full film (owner order 2026-12-10): a language that joins a chapter plan later gets its native titles from the writer after its render, once; the list reaches the film's
YouTube description; a full film without a valid list is reported (the stage is degraded); and a description is soft (dark words refused in every language)."""

import asyncio
import json

import pytest
from test_youtube_chapters import Gen, make, rendered, timeline

from app.agents.chapters import ChapterWriter
from app.core.ai_config import ai_config
from app.covers import text_gate as TG
from app.covers import title_rules as TR
from app.documentary import film_chapters as FC
from app.documentary import youtube_chapters as YT
from app.documentary import youtube_description as YD


def test_a_language_that_joins_the_plan_later_gets_its_chapters_once_and_they_are_in_its_description(
    db_session, monkeypatch
):
    case, _, bp, row = make(db_session, Gen())
    video = rendered(db_session, case, row, bp, *timeline(), language="de")
    assert YT.resolve(db_session, case, video).status == "no_plan"
    gen = Gen()
    monkeypatch.setattr(FC, "ChapterWriter", lambda: ChapterWriter(gen=gen))
    out = asyncio.run(FC.ensure(db_session, case, video))
    assert out["status"] == "ok" and out["written"] and out["chapters"] >= 3
    assert gen.calls.count("chapter_writer") >= 1 and all(
        "chapters" not in p for _, p in gen.payloads if _ == "chapter_writer"
    )
    assert video.youtube_description.count("00:00 Chapter B01") == 1
    calls = len(gen.calls)
    again = asyncio.run(FC.ensure(db_session, case, video))
    assert again["status"] == "ok" and not again["written"] and len(gen.calls) == calls


@pytest.mark.parametrize(
    ("language", "dark", "soft"),
    [
        (
            "en",
            "Her remains were found in two places, blood on the floor.",
            "The search led the police to a flat in Sutton.",
        ),
        ("de", "Die Leiche wurde zerstückelt gefunden.", "Die Polizei fand sie nach drei Tagen."),
        ("es", "Los restos aparecieron desmembrados.", "La policía la encontró tres días después."),
        ("it", "Il cadavere fu trovato smembrato.", "La polizia la trovò dopo tre giorni."),
        (
            "fr",
            "Le cadavre fut retrouvé démembré.",
            "La police l'a retrouvée trois jours plus tard.",
        ),
        ("pt", "O cadáver foi encontrado desmembrado.", "A polícia a encontrou três dias depois."),
        ("tr", "Ceset parçalanmış halde bulundu.", "Polis onu üç gün sonra buldu."),
        ("ar", "عُثر على رفات الضحية وعلى الدم.", "عثرت الشرطة عليها بعد ثلاثة أيام."),
    ],
)
def test_a_dark_word_is_refused_in_every_language_and_a_soft_text_passes(language, dark, soft):
    assert (
        "dark or graphic" in TR.dark_refusal(dark, language)
        and TR.dark_refusal(soft, language) is None
    )
    assert TR.dark_words(language) and all(e["use"] for e in TR.dark_words(language))


def test_the_question_remains_is_no_dark_word():
    assert TR.dark_refusal("The question remains open.", "en") is None


def test_the_description_gate_refuses_a_dark_word_and_only_a_description(db_session):
    case, _, _, _ = make(db_session, Gen())
    assert "dark or graphic" in TG.refusal(case, "en", "description", "Her remains were found.")
    assert TG.refusal(case, "en", "film_title", "Remains of the day in Sutton") is None
    issues = YD.check(
        "Her remains were found near the fields. " + "The police searched the area. " * 8,
        case,
        "en",
        None,
        set(),
    )
    assert any(i["type"] == "dark_word" and i["severity"] == "error" for i in issues)


def test_the_description_is_short_by_config_and_the_writers_are_told_the_target_and_the_words():
    low, high = ai_config.description_settings().target_characters
    assert (low, high) == (
        600,
        900,
    ) and ai_config.covers_settings().description_max_characters == high
    assert TG._limits("description", "en")["characters_target"] == [low, high]
    assert json.dumps(TR.dark_words("en"))


def test_the_chapter_writer_refuses_a_dark_chapter_title_and_writes_it_again():
    from app.agents.chapters import ChapterWriter

    assert "dark or graphic" in ChapterWriter.precheck(
        "story_chapter:B07", "The post-mortem findings", "en"
    )
    assert ChapterWriter.precheck("story_chapter:B07", "The River Wandle, Mitcham", "en") is None


def test_a_film_that_cannot_hold_a_valid_list_is_reported_with_the_reason_not_given_invented_chapters(
    db_session,
):
    case, _, bp, row = make(db_session, Gen())
    video = rendered(db_session, case, row, bp, *timeline(step=1.0, first=0.0), duration=60.0)
    out = asyncio.run(FC.ensure(db_session, case, video))
    assert (
        out["status"] == "omitted"
        and "fewer than 3" in out["reason"]
        and out["chapters"] == 0
        and not out["written"]
    )
    assert "00:00" not in (video.youtube_description or "")


def test_the_description_gate_also_refuses_a_word_that_hints_at_doubt_so_the_adaptation_is_asked_again(
    db_session,
):
    case, _, _, _ = make(db_session, Gen())
    assert "hints" in TG.refusal(
        case, "it", "description", "Un'indagine che avrebbe portato ben oltre quel luogo."
    )
