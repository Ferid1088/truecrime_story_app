"""The code checks of every title, cover text and description (no model judges a text; the owner reviews them on the Title Review page): a text that passes `text_gate.refusal` is accepted and releasable
without any model call, a code violation (discouraged word, a name or a wrong length in a cover text, guilt in an unsolved case, a title over its limit) blocks the release and is shown with its reason, and the
writer (`text_writer`) is asked again only for a refused or an empty text, each new text checked by code."""

import asyncio
import json

import pytest
from test_text_gate import review  # noqa: F401

from app.core.ai_config import ai_config
from app.covers import text_gate as TG
from app.covers import text_writer as TW
from app.providers.generation.base import GenerationResult

RESULT = GenerationResult(text="{}", model="m", provider="fake")


class Models:
    """The text writer, answering from a list; any other agent (a judge, for instance) is an error."""

    def __init__(self, rewrites=()):
        self.rewrites, self.asked = list(rewrites), []

    async def __call__(self, name, gen, user, **kw):
        self.asked.append((name, json.loads(user)))
        assert name == "texts_theme_writer", f"no agent but the writer may be asked: {name}"
        return {"text": self.rewrites.pop(0)}, RESULT


@pytest.fixture()
def models(monkeypatch, db_session):
    monkeypatch.setattr(TW, "story_of", lambda db, case: "He had an affair with the nanny and she betrayed him.")
    made = Models()
    monkeypatch.setattr(TW, "run_agent", made)
    return made


def _set_cover(db, case, key, text):
    TG.edit(db, case, "en", "cover_text", key, text)


def test_texts_that_pass_the_code_checks_are_releasable_without_any_model_call(db_session, review, models):  # noqa: F811
    items = TG.status(db_session, review, "en")["items"]
    assert {t["status"] for t in items} == {"ok"} and all(t["reason"] is None for t in items)
    assert TG.release(db_session, review, "en")["released"] is True
    assert models.asked == []


def test_a_code_violation_blocks_the_release_and_is_shown_with_its_reason(db_session, review, models):  # noqa: F811
    _set_cover(db_session, review, "C1", "The rape she hid")
    TG.edit(db_session, review, "en", "short_title", "C1", "Did the rape lead to her death?")
    _set_cover(db_session, review, "C2", "one two three four five six seven eight")
    review.people_json = json.dumps(["Sarah Mayhew"])
    db_session.commit()
    _set_cover(db_session, review, "long", "Sarah Mayhew and a double life")
    items = {t["id"]: t for t in TG.status(db_session, review, "en")["items"]}
    assert "assault" in items["cover_text:C1"]["reason"] and items["cover_text:C1"]["status"] == "refused"
    assert items["short_title:C1"]["status"] == "refused"
    assert "8 words" in items["cover_text:C2"]["reason"]
    assert "sarah" in items["cover_text:long"]["reason"].casefold()
    with pytest.raises(TG.TextError, match="fail the code checks"):
        TG.release(db_session, review, "en")
    assert models.asked == []


def test_a_statement_of_guilt_in_an_unsolved_case_is_refused_and_allowed_in_a_solved_one(db_session, review, models):  # noqa: F811
    review.resolution_status = "UNSOLVED"
    db_session.commit()
    TG.edit(db_session, review, "en", "short_title", "C1", "The killer who walked free")
    assert next(t for t in TG.status(db_session, review, "en")["items"] if t["id"] == "short_title:C1")["status"] == "refused"
    review.resolution_status = "SOLVED"
    db_session.commit()
    assert next(t for t in TG.status(db_session, review, "en")["items"] if t["id"] == "short_title:C1")["status"] == "ok"


def test_a_title_over_its_character_limit_is_refused(db_session, review, models):  # noqa: F811
    TG.edit(db_session, review, "en", "short_title", "C1", "word " * 80)
    item = next(t for t in TG.status(db_session, review, "en")["items"] if t["id"] == "short_title:C1")
    assert item["status"] == "refused" and "characters" in item["reason"]


def test_the_status_payload_has_no_judge_fields(db_session, review, models):  # noqa: F811
    item = TG.status(db_session, review, "en")["items"][0]
    assert set(item) == {"kind", "key", "label", "text", "id", "status", "reason", "proposed"}


def test_a_refused_text_is_written_again_until_the_code_accepts_it(db_session, review, models):  # noqa: F811
    _set_cover(db_session, review, "C1", "The rape she hid")
    models.rewrites = ["another rape story here", "The hidden double life"]
    result = asyncio.run(TG.enforce(db_session, review, "en", object()))
    assert result["refused"] == 1 and result["rewritten"] == ["Short 1 cover text"] and result["failed"] == []
    assert next(t for t in TG.items(db_session, review, "en") if t["key"] == "C1" and t["kind"] == "cover_text")["text"] == "The hidden double life"
    assert [n for n, _ in models.asked] == ["texts_theme_writer"] * 2
    assert all(t["status"] == "ok" for t in TG.status(db_session, review, "en")["items"])


def test_a_text_that_still_fails_after_every_try_stays_visible_and_is_reported(db_session, review, models, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ai_config.covers_settings().text_writer, "attempts", 2)
    _set_cover(db_session, review, "C1", "The rape she hid")
    models.rewrites = ["a rape again", "a rape once more"]
    result = asyncio.run(TG.enforce(db_session, review, "en", object()))
    assert result["failed"] == ["Short 1 cover text"] and result["rewritten"] == []
    item = next(t for t in TG.status(db_session, review, "en")["items"] if t["id"] == "cover_text:C1")
    assert item["status"] == "refused" and item["text"] == "The rape she hid"


def test_a_cover_title_that_does_not_fit_is_reported_as_skipped_and_the_other_covers_go_on(db_session, review, monkeypatch):  # noqa: F811
    from app.covers import compose as C
    from app.covers import photo_gate as PG
    from app.covers import variants as V

    calls = []

    def render(db, case, language, key, **kw):
        calls.append(key)
        if key == "C1":
            raise C.CoverError("the title does not fit its place even at the smallest size")
        return [object()]

    monkeypatch.setattr(V, "render", render)
    made, skipped = PG.make_covers(db_session, review, ["en"], {"long": 1, "C1": 2, "C2": 1}, {1: "someone", 2: "someone"})
    assert made == 2 and calls == ["long", "C1", "C2"]
    assert skipped == [{"language": "en", "key": "C1", "reason": "the title does not fit its place even at the smallest size"}]


def test_releasing_the_texts_of_a_language_makes_its_covers_with_the_photographs_the_owner_already_chose(db_session, review, models, client, monkeypatch):  # noqa: F811
    from app.covers import photo_gate as PG
    from app.db.models import CoverPhotoApproval

    db_session.query(CoverPhotoApproval).delete()
    db_session.add(CoverPhotoApproval(case_id=review.id, approved_by="owner", photo_ids_json=json.dumps({"assignment": {"long": 7, "C1": 8}, "override": [8]})))
    db_session.commit()
    made = []
    monkeypatch.setattr(PG, "owners_of_photos", lambda db, c, language: {7: "victim", 8: "victim"})
    monkeypatch.setattr(PG.V, "render", lambda db, c, language, key, **kw: made.append((language, key, kw["photo_asset_id"], kw["face_override"])) or [object()])
    done = client.post(f"/api/cases/{review.id}/texts/en/release", json={})
    assert done.status_code == 200 and done.json()["released"] is True and done.json()["covers"]["made"] == 2
    assert sorted(made) == [("en", "C1", 8, True), ("en", "long", 7, False)]
    db_session.query(CoverPhotoApproval).delete()
    db_session.commit()


def test_the_owners_direction_for_a_case_goes_to_the_writer(db_session, review, models, monkeypatch):  # noqa: F811
    monkeypatch.setitem(ai_config.covers_settings().text_writer.case_directions, review.id, "name the murder and the indicated abuse")
    item = [t for t in TG.items(db_session, review, "en") if t["text"].strip()][0]
    models.rewrites = ["a new text"]
    asyncio.run(TW.rewrite(db_session, review, "en", object(), {**item, "label": "x"}, "refused", [], {}))
    assert [sent["owner_direction"] for _, sent in models.asked] == ["name the murder and the indicated abuse"]


def _violate_the_film_title(db, case, title="The rape of a quiet town"):
    from app.identity.titles import sync_identity

    sync_identity(db, case, "en", title=title)


def _publish_the_film_title(db, case, language="en"):
    from app.identity.titles import get_identity

    ident = get_identity(db, case.id, language)
    ident.published = True
    ident.published_title = ident.editorial_title
    db.commit()


def test_the_new_title_of_a_published_film_is_reported_not_written_and_the_other_texts_go_on(db_session, review, models):  # noqa: F811
    """Case 445's film title is published: enforce crashed on it (HTTP 500) and no other text was checked."""
    _violate_the_film_title(db_session, review)
    _set_cover(db_session, review, "C1", "The rape she hid")
    first = TG.items(db_session, review, "en")
    _publish_the_film_title(db_session, review)
    models.rewrites = ["عنوان تازه درباره خیانت پنهان و هوس ممنوع", "متن تازه جلد درباره خیانت پنهان"]
    result = asyncio.run(TG.enforce(db_session, review, "en", object()))
    assert result["locked"] == [{"label": "Film title", "kind": "film_title", "key": "film", "old": first[0]["text"], "proposed": "عنوان تازه درباره خیانت پنهان و هوس ممنوع"}]
    assert result["rewritten"] == ["Short 1 cover text"] and result["failed"] == []
    from app.identity.titles import get_identity
    assert get_identity(db_session, review.id, "en").editorial_title == first[0]["text"]          # the published title is untouched


def test_a_published_title_changes_only_with_the_explicit_revision(db_session, review, models):  # noqa: F811
    from app.identity.titles import get_identity

    _publish_the_film_title(db_session, review)
    with pytest.raises(TG.TextLocked):
        TG.edit(db_session, review, "en", "film_title", "film", "عنوان تازه درباره خیانت")
    TG.edit(db_session, review, "en", "film_title", "film", "عنوان تازه درباره خیانت", revise=True)
    ident = get_identity(db_session, review.id, "en")
    assert ident.editorial_title == "عنوان تازه درباره خیانت" and ident.title_version == 2


def test_the_proposal_for_a_locked_title_is_kept_shown_beside_the_text_and_dropped_when_the_owner_writes_his_own(db_session, review, models):  # noqa: F811
    _violate_the_film_title(db_session, review)
    _publish_the_film_title(db_session, review)
    models.rewrites = ["عنوان پیشنهادی درباره خیانت پنهان و هوس ممنوع"]
    asyncio.run(TG.enforce(db_session, review, "en", object()))
    film = next(t for t in TG.status(db_session, review, "en")["items"] if t["id"] == "film_title:film")
    assert film["proposed"] == "عنوان پیشنهادی درباره خیانت پنهان و هوس ممنوع" and film["status"] == "refused"
    TG.edit(db_session, review, "en", "film_title", "film", "عنوان خود مالک درباره خیانت", revise=True)
    assert next(t for t in TG.status(db_session, review, "en")["items"] if t["id"] == "film_title:film")["proposed"] is None


def test_an_empty_text_is_written_by_enforce_like_a_refused_one(db_session, review, models):  # noqa: F811
    from app.db.models import ShortClip

    clip = db_session.query(ShortClip).filter_by(case_id=review.id, language="en", clip_key="C2").first()
    script = json.loads(clip.script_json)
    script["package"]["title"] = ""
    clip.script_json = json.dumps(script)
    db_session.commit()
    assert next(t for t in TG.items(db_session, review, "en") if t["kind"] == "short_title" and t["key"] == "C2")["text"] == ""
    models.rewrites = ["عنوان تازه کوتاه درباره خیانت پنهان"]
    result = asyncio.run(TG.enforce(db_session, review, "en", object()))
    assert result["rewritten"] == ["Short 2 title"] and result["failed"] == []
    assert next(t for t in TG.items(db_session, review, "en") if t["kind"] == "short_title" and t["key"] == "C2")["text"] == "عنوان تازه کوتاه درباره خیانت پنهان"
