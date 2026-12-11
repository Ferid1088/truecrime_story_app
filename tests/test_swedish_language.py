"""Swedish (sv) is an optional production language of Autopilot2 (owner order 2026-12-11): every language-keyed block of the config that names the eight film languages names it too,
it has a voice pool, a native-speech layer and a style guide, and the languages the main Autopilot produces stay the same."""

import json
from pathlib import Path

import pytest

from app.core.ai_config import ai_config
from app.documentary.spoken import STYLE_GUIDES

CONFIG = Path(__file__).resolve().parents[1] / "config"
FILM = {"en", "de", "ar", "es", "it", "fr", "pt", "tr"}
# Blocks that name the film languages on purpose without Swedish: the main Autopilot's own list, the research languages and the production list (Swedish is optional).
LEFT_OUT = {("parameters/autopilot.json", "/autopilot/languages"), ("parameters/research.json", "/youtube_research/languages"),
            ("parameters/research.json", "/transcript_ingestion/preferred_languages"), ("parameters/story.json", "/multilingual/production_languages"),
            ("parameters/identity.json", "/creative_pack/languages")}          # the creative pack adds Swedish per case (app/covers/case_languages.py)
# Blocks written for an account or a studio the owner has not made for Swedish yet.
NOT_YET = {("meta_publishing.json", "/instagram/accounts"), ("meta_publishing.json", "/facebook/pages"), ("studio_registry.json", "/profiles"), ("youtube_publishing.json", "/end_screen/handles")}


def walk(node, path):
    if isinstance(node, dict):
        if "tr" in node and len(set(node) & FILM) >= 4:
            yield path, set(node)
        for key, value in node.items():
            yield from walk(value, f"{path}/{key}")
    elif isinstance(node, list):
        if "tr" in node and len(set(node) & FILM) >= 4:
            yield path, set(node)
        for value in node:
            yield from walk(value, path)


def blocks():
    for file in sorted(CONFIG.rglob("*.json")):
        if "native_speech" in file.name:
            continue
        for path, names in walk(json.loads(file.read_text(encoding="utf-8")), ""):
            yield str(file.relative_to(CONFIG)), path, names


def test_every_block_that_names_the_film_languages_names_swedish_too():
    missing = [(file, path) for file, path, names in blocks() if "sv" not in names and (file, path) not in LEFT_OUT | NOT_YET]
    assert missing == []


def test_swedish_is_producible_but_not_a_default_production_language():
    assert "sv" in ai_config.multilingual.producible_languages and "sv" in ai_config.multilingual.optional_production_languages
    assert "sv" not in ai_config.multilingual.production_languages and ai_config.multilingual.language_catalog["sv"].brave_search_lang == "sv"


def test_swedish_has_a_voice_pool_a_native_speech_layer_and_a_style_guide():
    from app.audiodrama.native_speech import native_speech
    pool = ai_config.audiodrama_settings().voices_by_language["sv"]
    assert len({v.id for v in pool}) >= 8 and {v.gender for v in pool} == {"female", "male"}
    assert native_speech("sv").present and native_speech("sv").calques() and STYLE_GUIDES["sv"].strip()


def test_the_swedish_channel_is_named_and_its_logo_exists():
    assert ai_config.channels["sv"].name == "ClueVera Sverige"
    assert (CONFIG.parent / ai_config.channels["sv"].logo).is_file()


@pytest.mark.parametrize("language", ["en", "de", "ar", "es", "it", "fr", "pt", "tr"])
def test_the_languages_of_the_main_autopilot_are_unchanged(language):
    assert language in ai_config.autopilot_settings().languages and "sv" not in ai_config.autopilot_settings().languages


def test_a_case_gets_swedish_texts_only_when_a_run_or_film_job_names_it(db_session):
    import uuid

    from conftest import _delete_case_tree

    from app.covers import case_languages as CL
    from app.db.models import AutopilotRun, Case, DocumentaryJob

    case = Case(canonical_title="Swedish scope", slug=f"sv-scope-{uuid.uuid4().hex[:8]}", language="en", origin="manual")
    db_session.add(case)
    db_session.commit()
    try:
        assert CL.languages_of(db_session, case) == ai_config.creative_pack.languages
        db_session.add(DocumentaryJob(case_id=case.id, languages_json='["de"]'))
        db_session.commit()
        assert "sv" not in CL.languages_of(db_session, case)
        db_session.add(DocumentaryJob(case_id=case.id, languages_json='["sv"]'))
        db_session.commit()
        assert CL.languages_of(db_session, case) == [*ai_config.creative_pack.languages, "sv"]
        other = Case(canonical_title="Swedish scope run", slug=f"sv-scope-{uuid.uuid4().hex[:8]}", language="en", origin="autopilot2")
        db_session.add(other)
        db_session.commit()
        db_session.add(AutopilotRun(case_id=other.id, candidate_id=None, languages_json='["en", "sv"]', status="running", steps_json="[]", estimate_json="{}"))
        db_session.commit()
        assert CL.optional_languages_of(db_session, other) == ["sv"]
    finally:
        _delete_case_tree(db_session, case.id)
        if "other" in locals():
            _delete_case_tree(db_session, other.id)
