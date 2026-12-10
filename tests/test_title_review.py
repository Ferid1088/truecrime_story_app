"""The title review page: the last cases with English texts, one case's texts with the photographs to choose from for each cover, the owner's choice of photographs, and his approval, which releases the English
texts, makes the English covers and writes every other language's texts from them."""

import asyncio
import json

import pytest
from test_text_gate import review  # noqa: F401

from app.core.ai_config import ai_config
from app.covers import title_review_api as API
from app.covers import photo_gate as PG
from app.covers import source_texts as ST
from app.covers import text_gate as TG
from app.providers.generation.base import GenerationResult

RESULT = GenerationResult(text="{}", model="m", provider="fake")


def test_the_page_lists_the_cases_with_english_texts_and_finds_one_by_a_word_of_its_name(db_session, review, client):  # noqa: F811
    found = client.get("/api/title-review/cases").json()["cases"]
    assert review.id in [c["id"] for c in found] and len(found) <= API.LAST
    row = next(c for c in found if c["id"] == review.id)
    assert row["review"] == "waiting" and row["title"] == review.canonical_title
    word = review.canonical_title.split()[0]
    assert review.id in [c["id"] for c in client.get("/api/title-review/cases", params={"q": word}).json()["cases"]]
    assert client.get("/api/title-review/cases", params={"q": "zzzz-no-such-case"}).json()["cases"] == []


def test_a_case_shows_the_film_and_each_short_with_their_texts_and_photograph_choice(db_session, review, client):  # noqa: F811
    body = client.get(f"/api/cases/{review.id}/title-review").json()
    assert [c["key"] for c in body["covers"]] == ["long", "C1", "C2"] and body["covers"][0]["label"] == "Full film" and body["covers"][1]["label"] == "Short 1"
    assert body["covers"][0]["title"]["kind"] == "film_title" and body["covers"][0]["cover_text"]["kind"] == "cover_text" and body["covers"][1]["title"]["kind"] == "short_title"
    assert body["review"] == "waiting" and body["language"] == "en" and body["propagation"] == {"state": "idle"}
    assert all({"asset_id", "person", "code", "image_url", "face_ok"} <= set(photo) for photo in body["photos"])          # every approved photograph of the case, with the person it shows


def test_the_payload_carries_the_code_status_of_each_text_and_no_judge_field(db_session, review, client):  # noqa: F811
    TG.edit(db_session, review, "en", "cover_text", "C1", "The rape she hid")
    body = client.get(f"/api/cases/{review.id}/title-review").json()
    texts = [t for c in body["covers"] for t in (c["title"], c["cover_text"])]
    assert all(set(t) == {"kind", "key", "label", "text", "id", "status", "reason", "proposed"} for t in texts)
    flagged = next(t for t in texts if t["id"] == "cover_text:C1")
    assert flagged["status"] == "refused" and "assault" in flagged["reason"] and {t["status"] for t in texts if t is not flagged} == {"ok"}
    assert not {"theme", "withheld", "judge", "verdict"} & set(json.dumps(body))


def test_a_photograph_that_is_not_an_approved_one_of_the_case_is_refused_and_an_empty_choice_removes_the_record(db_session, review):  # noqa: F811
    with pytest.raises(PG.PhotoGateError, match="Unknown covers"):
        PG.record_assignment(db_session, review, "owner", {"C9": 1}, "en")
    with pytest.raises(PG.PhotoGateError, match="not approved photographs"):
        PG.record_assignment(db_session, review, "owner", {"long": 999999}, "en")
    assert PG.record_assignment(db_session, review, "owner", {}, "en")["finished"] is False


def test_the_approval_needs_every_english_text_to_pass_and_then_releases_them_and_starts_the_other_languages(db_session, review, client, monkeypatch):  # noqa: F811
    started = []
    made = []
    async def write_others(case_id):
        started.append(case_id)
    monkeypatch.setattr(API, "_write_others", write_others)
    monkeypatch.setattr(API.PG, "make_for_language", lambda *args: made.append(True) or None)
    TG.edit(db_session, review, "en", "cover_text", "C1", "The rape she hid")
    refused = client.post(f"/api/cases/{review.id}/title-review/approve")
    assert refused.status_code == 409                                                       # a text fails the code checks
    TG.edit(db_session, review, "en", "cover_text", "C1", "The hidden double life")
    done = client.post(f"/api/cases/{review.id}/title-review/approve")
    assert done.status_code == 200 and done.json()["released"] is True and started == [review.id]
    retried = client.post(f"/api/cases/{review.id}/title-review/approve")
    assert retried.status_code == 200 and len(made) == 1, "retrying a partial approval must not render the covers again"
    assert client.get(f"/api/cases/{review.id}/title-review").json()["review"] == "approved"
    TG.edit(db_session, review, "en", "short_title", "C1", "عنوان تازه که بعد از تأیید عوض شد")
    assert client.get(f"/api/cases/{review.id}/title-review").json()["review"] == "changed"          # a change after the approval voids it


class Writer:
    """The source writer answers a version of every text it is given."""

    def __init__(self):
        self.asked = []

    async def __call__(self, name, gen, user, **kw):
        sent = json.loads(user)
        self.asked.append((name, sent))
        assert name == "texts_source_writer", name
        return {"texts": [{"id": t["id"], "text": f"{sent['target_language']}: {t['text']}"} for t in sent["texts"]]}, RESULT


def test_every_other_language_gets_a_version_of_the_approved_english_texts(db_session, review, monkeypatch):  # noqa: F811
    from app.shortform import pack as PK

    TG.release(db_session, review, "en")
    monkeypatch.setattr(PK, "source_language", lambda: "en")
    writer = Writer()
    monkeypatch.setattr(ST, "run_agent", writer)
    result = asyncio.run(ST.propagate(db_session, review, object(), ["de"]))
    assert "en" not in result["languages"] and result["languages"] == ["de"] and result["written"]["de"] >= 1
    asked = next(sent for name, sent in writer.asked if name == "texts_source_writer")
    assert asked["source_language"] == "English" and asked["target_language"] == "German" and {t["kind"] for t in asked["texts"]} == {"film_title", "cover_text", "short_title", "description"}
    assert asked["name_rule"]["victim_name_in_title"] is True and asked["discouraged_words"]
    from app.covers import proposals as P

    assert P.current(db_session, review.id, "de")["C1"].title.startswith("German: ")                  # the German cover text of Short 1 is a version of the English one
    assert ST.state(db_session, review.id)["state"] == result["state"]


def test_a_propagation_without_the_release_of_the_english_texts_is_refused(db_session, review):  # noqa: F811
    with pytest.raises(ST.SourceTextsError, match="not approved"):
        asyncio.run(ST.propagate(db_session, review, object(), ["de"]))


def test_the_photographs_are_the_ones_a_cover_may_show_each_once_and_never_a_place_or_a_dead_body(monkeypatch):
    """Case 446's photographs are news images that only the owner's standing instruction clears (the list was empty because it asked for the strict approval); an upload has no subject type; a place and an
    autopsy picture are never offered; a photograph listed under two names is one choice."""
    from types import SimpleNamespace

    def asset(i, subject_type="", description=""):
        return SimpleNamespace(id=i, subject_type=subject_type, description=description)

    assets = {1: asset(1, "person"), 2: asset(2, "place"), 3: asset(3), 4: asset(4, "person", "A post-mortem close-up of the face"), 5: asset(5)}
    monkeypatch.setattr(API.V, "cleared", lambda a: (a.id != 3, "why"))
    photo = lambda i: {"asset_id": i, "code": f"VIS_{i}", "image_url": f"/api/visuals/{i}/file", "width": 1, "height": 1, "authorized": False, "face": {"ok": i == 1}}      # noqa: E731
    people = [{"name": "Victim", "photos": [photo(1), photo(2), photo(3), photo(4)]}, {"name": "Same photo, other name", "photos": [photo(1), photo(5)]}]
    listed = API._photos(SimpleNamespace(get=lambda model, key: assets.get(key)), people)
    assert [(p["asset_id"], p["person"]) for p in listed] == [(1, "Victim"), (5, "Same photo, other name")] and listed[0]["face_ok"] is True


def test_a_pinned_case_is_listed_besides_the_last_five(db_session, review, client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ai_config.covers_settings(), "title_review_pinned_case_ids", [review.id])
    monkeypatch.setattr(API, "LAST", 0)
    assert [c["id"] for c in client.get("/api/title-review/cases").json()["cases"]] == [review.id]


def test_a_cover_text_that_breaks_the_word_limit_is_written_again_shorter(db_session, review, monkeypatch):  # noqa: F811
    from app.shortform import pack as PK

    TG.release(db_session, review, "en")
    monkeypatch.setattr(PK, "source_language", lambda: "en")

    class LongThenShort(Writer):
        async def __call__(self, name, gen, user, **kw):
            sent = json.loads(user)
            if name == "texts_source_writer" and not any("problem" in t for t in sent["texts"]):
                self.asked.append((name, sent))
                return {"texts": [{"id": t["id"], "text": " ".join(["word"] * 25) if t["kind"] == "cover_text" else t["text"]} for t in sent["texts"]]}, RESULT
            if name == "texts_source_writer":
                self.asked.append((name, sent))
                return {"texts": [{"id": t["id"], "text": "one two three four five six"} for t in sent["texts"]]}, RESULT
            return await super().__call__(name, gen, user, **kw)

    writer = LongThenShort()
    monkeypatch.setattr(ST, "run_agent", writer)
    result = asyncio.run(ST.propagate(db_session, review, object(), ["fr"]))
    assert any("problem" in t for name, sent in writer.asked for t in sent["texts"]) and not [f for f in result["failed"] if "words" in f["why"]]
