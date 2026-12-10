"""A Short that becomes a Studio clip gets its title from its own words (the old one belonged to the clip it replaced) and no cover text; a text that fails the code checks is an error."""

import json

import pytest
from test_host import _plan_story

from app.core.ai_config import ai_config
from app.covers import text_gate as TG
from app.covers import text_writer as TW
from app.db.models import CoverProposal, ShortClip
from app.providers.generation.base import GenerationResult
from app.publishing import hook_titles as HT
from app.shortform import studio_texts as ST

WORDS = "پرستار با شوهر او در اتاق خواب بود و کسی نباید می فهمید"


@pytest.fixture()
def clip(db_session):
    case, master, _ = _plan_story(db_session)
    row = ShortClip(case_id=case.id, language="fa", clip_key="C1", kind="native", story_version_id=master.id, version=2, status="valid", script_json=json.dumps({"hook": WORDS, "story": "ادامه", "avatar": "لینک"}))
    db_session.add(row)
    db_session.commit()
    return row


def _fakes(monkeypatch):
    async def title(gen, db, case, language, key, **kw):
        return {"candidates": [{"title": "عنوان تازه از حرف های همین کلیپ"}], "winner": 0, "backup": 0}

    async def agent(name, gen, user, **kw):
        assert name == "texts_theme_writer", name
        return {"text": "متن تازه روی جلد کلیپ"}, GenerationResult(text="{}", model="m", provider="fake")

    monkeypatch.setattr(HT, "write", title)
    monkeypatch.setattr(TW, "run_agent", agent)
    monkeypatch.setattr("app.providers.generation.get_generation_provider", lambda: object())


def test_a_new_short_gets_a_title_from_its_own_words_and_no_cover_text(db_session, clip, monkeypatch):
    _fakes(monkeypatch)
    done = ST.ensure(db_session, clip)
    assert done["title"].startswith("عنوان تازه") and set(done) == {"title"}
    assert json.loads(clip.script_json)["package"]["title"] == done["title"]
    assert db_session.query(CoverProposal).filter_by(case_id=clip.case_id).count() == 0


def test_a_short_that_has_its_texts_is_left_alone(db_session, clip, monkeypatch):
    _fakes(monkeypatch)
    ST.ensure(db_session, clip)
    assert ST.ensure(db_session, clip) is None


def test_a_text_that_fails_the_code_checks_is_an_error_not_an_old_text(db_session, clip, monkeypatch):
    _fakes(monkeypatch)
    monkeypatch.setattr(TG, "refusal", lambda *args: "refused by the code checks")
    with pytest.raises(ST.ShortTextsFailed):
        ST.ensure(db_session, clip)
    assert "package" not in json.loads(clip.script_json)


def test_a_title_the_model_does_not_give_is_asked_for_again(db_session, clip, monkeypatch):
    _fakes(monkeypatch)
    calls = []

    async def flaky(gen, db, case, language, key, **kw):
        calls.append(1)
        if len(calls) == 1:
            raise ValueError("the model gave no usable title")
        return {"candidates": [{"title": "عنوان تازه از حرف های همین کلیپ"}], "winner": 0, "backup": 0}

    monkeypatch.setattr(HT, "write", flaky)
    assert ST.ensure(db_session, clip)["title"].startswith("عنوان تازه") and len(calls) == 2


def test_a_case_with_an_owner_direction_gets_its_short_title_from_the_text_writer(db_session, clip, monkeypatch):
    _fakes(monkeypatch)
    monkeypatch.setitem(ai_config.covers_settings().text_writer.case_directions, clip.case_id, "name the murder")

    async def no_standard_writer(*args, **kw):
        raise AssertionError("the standard title writer does not know the owner's direction")

    monkeypatch.setattr(HT, "write", no_standard_writer)
    done = ST.ensure(db_session, clip)
    assert done["title"] == "متن تازه روی جلد کلیپ"
