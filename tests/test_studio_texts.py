"""A Short that becomes a Studio clip gets its title and cover text from its own words (the old ones belonged to the clip it replaced); a text that is off the owner's theme is an error."""

import json

import pytest
from test_host import _plan_story

from app.core.ai_config import ai_config
from app.covers import proposals as P
from app.covers import theme_gate as TH
from app.db.models import CoverProposal, ShortClip
from app.providers.generation.base import GenerationResult
from app.publishing import hook_titles as HT
from app.shortform import studio_texts as ST

WORDS = "پرستار با شوهر او در اتاق خواب بود و کسی نباید می فهمید"


@pytest.fixture()
def clip(db_session):
    case, master, _ = _plan_story(db_session)
    db_session.add(CoverProposal(case_id=case.id, language="fa", cover_key="C1", kind="short", version=1, source="agent", status="open", title="متن قدیمی روی جلد برای کلیپ پیشین", scene_prompt=""))
    row = ShortClip(case_id=case.id, language="fa", clip_key="C1", kind="native", story_version_id=master.id, version=2, status="valid", script_json=json.dumps({"hook": WORDS, "story": "ادامه", "avatar": "لینک"}))
    db_session.add(row)
    db_session.commit()
    return row


def _fakes(monkeypatch, ok: bool):
    async def title(gen, db, case, language, key, **kw):
        return {"candidates": [{"title": "عنوان تازه از حرف های همین کلیپ"}], "winner": 0, "backup": 0}

    async def agent(name, gen, user, **kw):
        sent = json.loads(user)
        if name == "texts_theme_judge":
            return {"verdicts": [{"id": t["id"], "ok": ok, "why": "not about the affair"} for t in sent["texts"]]}, GenerationResult(text="{}", model="m", provider="fake")
        return {"text": "متن تازه روی جلد درباره همین کلیپ و راز خانه"}, GenerationResult(text="{}", model="m", provider="fake")

    monkeypatch.setattr(HT, "write", title)
    monkeypatch.setattr(TH, "run_agent", agent)
    monkeypatch.setattr("app.providers.generation.get_generation_provider", lambda: object())


def test_a_new_short_gets_a_title_and_a_cover_text_from_its_own_words(db_session, clip, monkeypatch):
    _fakes(monkeypatch, True)
    done = ST.ensure(db_session, clip)
    assert done["title"].startswith("عنوان تازه") and done["cover_kept"] is False
    assert json.loads(clip.script_json)["package"]["title"] == done["title"]
    cover = P.current(db_session, clip.case_id, "fa")["C1"]
    assert cover.version == 2 and cover.title == done["cover_text"] and cover.source == "agent"


def test_a_short_that_has_its_texts_is_left_alone(db_session, clip, monkeypatch):
    _fakes(monkeypatch, True)
    ST.ensure(db_session, clip)
    assert ST.ensure(db_session, clip) is None


def test_the_cover_the_owner_approved_keeps_its_text_and_is_reported(db_session, clip, monkeypatch):
    _fakes(monkeypatch, True)
    P.current(db_session, clip.case_id, "fa")["C1"].status = "approved"
    db_session.commit()
    assert ST.ensure(db_session, clip)["cover_kept"] is True
    assert P.current(db_session, clip.case_id, "fa")["C1"].version == 1


def test_a_text_off_the_theme_is_an_error_not_an_old_text(db_session, clip, monkeypatch):
    _fakes(monkeypatch, False)
    with pytest.raises(ST.ShortTextsFailed):
        ST.ensure(db_session, clip)
    assert "package" not in json.loads(clip.script_json)


def test_a_title_the_model_does_not_give_is_asked_for_again(db_session, clip, monkeypatch):
    _fakes(monkeypatch, True)
    calls = []

    async def flaky(gen, db, case, language, key, **kw):
        calls.append(1)
        if len(calls) == 1:
            raise ValueError("the model gave no usable title")
        return {"candidates": [{"title": "عنوان تازه از حرف های همین کلیپ"}], "winner": 0, "backup": 0}

    monkeypatch.setattr(HT, "write", flaky)
    assert ST.ensure(db_session, clip)["title"].startswith("عنوان تازه") and len(calls) == 2


def test_a_case_with_an_owner_direction_gets_its_short_title_from_the_theme_writer(db_session, clip, monkeypatch):
    _fakes(monkeypatch, True)
    monkeypatch.setitem(ai_config.covers_settings().theme_gate.case_directions, clip.case_id, "name the murder")

    async def no_standard_writer(*args, **kw):
        raise AssertionError("the standard title writer does not know the owner's direction")

    monkeypatch.setattr(HT, "write", no_standard_writer)
    done = ST.ensure(db_session, clip)
    assert done["title"] == "متن تازه روی جلد درباره همین کلیپ و راز خانه"
