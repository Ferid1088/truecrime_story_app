"""The owner's review of Persian titles and cover texts before any cover is made: every text is listed, each can be corrected, the release is bound to exactly the texts he saw, a changed text
voids it, and no cover of that language is rendered without a valid release. Other languages are not held."""

import json

import pytest
from test_host import _plan_story

from app.core.ai_config import ai_config
from app.covers import description_draft as DD
from app.covers import text_gate as TG
from app.covers import variants as V
from app.db.models import CoverProposal, ShortClip, TextApproval

KEYS = ["long", "C1", "C2"]


@pytest.fixture()
def review(db_session, monkeypatch):
    monkeypatch.setattr(ai_config.covers_settings(), "text_review_languages", ["en"])
    case, master, _ = _plan_story(db_session)
    from app.identity.titles import sync_identity

    sync_identity(db_session, case, "en", title="عنوان فیلم برای آزمایش بازبینی متن")
    for key in KEYS:
        db_session.add(CoverProposal(case_id=case.id, language="en", cover_key=key, kind="long" if key == "long" else "short", version=1, source="agent", status="open",
                                     title=f"متن روی جلد {key} آزمایش", scene_prompt=""))
        if key != "long":
            db_session.add(ShortClip(case_id=case.id, language="en", clip_key=key, kind="native", story_version_id=master.id, version=1, status="valid",
                                     script_json=json.dumps({"package": {"title": f"عنوان کوتاه {key}"}})))
    DD.put(db_session, case.id, "en", "A secret double life.\n\nNobody knew what happened next.")
    db_session.commit()
    return case


def test_every_text_the_owner_reviews_is_listed_in_the_order_of_the_film(db_session, review):
    listed = TG.items(db_session, review, "en")
    assert [(t["kind"], t["key"]) for t in listed] == [("film_title", "film"), ("cover_text", "long"), *[(kind, key) for key in KEYS[1:] for kind in ("short_title", "cover_text")], ("description", "film")]
    assert listed[0]["text"] == "عنوان فیلم برای آزمایش بازبینی متن" and listed[2]["text"] == "عنوان کوتاه C1" and listed[3]["text"].startswith("متن روی جلد C1")


def test_no_cover_is_made_before_the_release_and_the_release_is_bound_to_the_texts_he_saw(db_session, review):
    with pytest.raises(TG.TextsNotReleased):
        TG.guard(db_session, review, "en")
    with pytest.raises(V.VariantError) as refused:
        V.render(db_session, review, "en", "C1")
    assert refused.value.reason == "texts_not_released"
    done = TG.release(db_session, review, "en", "owner")
    assert done["released"] is True and done["released_by"] == "owner"
    TG.guard(db_session, review, "en")                                                          # released: nothing stops a cover now
    TG.edit(db_session, review, "en", "cover_text", "C2", "متن تازه روی جلد دوم که مالک اصلاح کرده است حالا")
    after = TG.status(db_session, review, "en")
    assert after["released"] is False and after["changed_since_release"] is True
    with pytest.raises(TG.TextsNotReleased):
        TG.guard(db_session, review, "en")


def test_a_correction_is_kept_as_the_owners_version_and_written_where_the_text_lives(db_session, review):
    TG.edit(db_session, review, "en", "cover_text", "C2", "متن اصلاح شده توسط مالک برای جلد سوم با کلمات کافی")
    TG.edit(db_session, review, "en", "short_title", "C1", "عنوان تازه که مالک نوشت")
    TG.edit(db_session, review, "en", "film_title", "film", "عنوان تازه فیلم که مالک نوشت برای آزمایش")
    current = {t["key"] + ":" + t["kind"]: t["text"] for t in TG.items(db_session, review, "en")}
    assert current["C2:cover_text"].startswith("متن اصلاح شده") and current["C1:short_title"] == "عنوان تازه که مالک نوشت" and current["film:film_title"].startswith("عنوان تازه فیلم")
    newest = db_session.query(CoverProposal).filter_by(case_id=review.id, language="en", cover_key="C2").order_by(CoverProposal.id.desc()).first()
    assert (newest.source, newest.version) == ("owner", 2)


def test_a_draft_is_saved_and_shown_with_its_code_status_without_any_model_call(db_session, review, monkeypatch):
    def no_model(*args, **kwargs):
        raise AssertionError("a model was asked")

    monkeypatch.setattr("app.agents.runner.run_agent", no_model)
    monkeypatch.setattr("app.covers.text_writer.run_agent", no_model)
    text = "متن تازه‌ای که مالک نوشته و باید باقی بماند"
    saved = TG.edit(db_session, review, "en", "short_title", "C1", text)
    draft = next(t for t in saved["items"] if t["id"] == "short_title:C1")
    assert draft["text"] == text and draft["status"] == "ok" and draft["reason"] is None and saved["released"] is False


def test_a_bad_correction_is_refused_and_an_empty_text_blocks_the_release(db_session, review):
    draft = TG.edit(db_session, review, "en", "cover_text", "C1", "کوتاه")                           # keep an unfinished draft
    short = next(t for t in draft["items"] if t["id"] == "cover_text:C1")
    assert short["text"] == "کوتاه" and short["status"] == "refused" and short["reason"]
    with pytest.raises(TG.TextError):
        TG.edit(db_session, review, "en", "short_title", "C1", "   ")
    clip = db_session.query(ShortClip).filter_by(case_id=review.id, language="en", clip_key="C2").one()
    clip.script_json = json.dumps({"package": {"title": ""}})
    db_session.commit()
    with pytest.raises(TG.TextError, match="empty"):
        TG.release(db_session, review, "en")
    assert db_session.query(TextApproval).filter_by(case_id=review.id).count() == 0


def test_a_language_that_is_not_reviewed_is_not_held_and_the_routes_work(db_session, review, client):
    TG.guard(db_session, review, "de")                                                          # German has no review
    assert client.get(f"/api/cases/{review.id}/texts/en").json()["released"] is False
    bad = client.put(f"/api/cases/{review.id}/texts/en/cover_text/C1", json={"text": "کوتاه"})
    assert bad.status_code == 200 and next(t for t in bad.json()["items"] if t["id"] == "cover_text:C1")["status"] == "refused"
    ok = client.put(f"/api/cases/{review.id}/texts/en/short_title/C1", json={"text": "عنوان اصلاح شده از راه مسیر"})
    assert ok.status_code == 200 and client.post(f"/api/cases/{review.id}/texts/en/release", json={}).status_code == 409
    client.put(f"/api/cases/{review.id}/texts/en/cover_text/C1", json={"text": "خیانت پنهان و رازی آشکار شد"})
    assert client.post(f"/api/cases/{review.id}/texts/en/release", json={}).json()["released"] is True
    assert client.delete(f"/api/cases/{review.id}/texts/en/release").json()["released"] is False
    assert client.get("/api/cases/999999/texts/en").status_code == 404


def test_an_adapted_film_title_is_approved_and_the_apps_own_title_choice_never_replaces_it(db_session, review):
    from app.db.models import CaseTitleCandidate
    from app.identity.titles import get_identity
    from app.naming import agent as A

    TG.edit(db_session, review, "it", "film_title", "film", "Sarah Mayhew: l'atroce segreto dei sacchi pesanti", source="adapted")
    ident = get_identity(db_session, review.id, "it")
    assert ident.title_source == "adapted" and ident.title_approved          # the bug: the later naming stage replaced it with an older candidate
    db_session.add(CaseTitleCandidate(case_id=review.id, language="it", title="Un'altra storia di borse pesanti", title_norm="x", status="candidate", memorability_score=0.99, curiosity_score=0.99, specificity_score=0.99, brevity_score=0.99, origin="generated"))
    db_session.commit()
    assert A.auto_select(db_session, review, "it") is None
    assert get_identity(db_session, review.id, "it").editorial_title == "Sarah Mayhew: l'atroce segreto dei sacchi pesanti"
    TG.edit(db_session, review, "de", "film_title", "film", "Ein Titel des Eigners")
    assert get_identity(db_session, review.id, "de").title_source == "owner"
