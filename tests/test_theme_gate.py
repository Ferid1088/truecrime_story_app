"""The owner's rule for every title and cover text: it must be about the erotic, sexual or betrayal side of the case. A text the paranoid judge refuses (or has not judged) is never shown to the owner, cannot be released,
is written again up to the configured number of tries (each judged) and stays withheld and reported when it still fails; the owner's own corrections are judged too."""

import asyncio
import json

import pytest
from test_text_gate import review  # noqa: F401

from app.core.ai_config import ai_config
from app.covers import text_gate as TG
from app.covers import theme_gate as TH
from app.providers.generation.base import GenerationResult

RESULT = GenerationResult(text="{}", model="m", provider="fake")


class Models:
    """A judge that refuses the texts it is told to refuse, and a writer that answers from a list."""

    def __init__(self, refuse=(), rewrites=()):
        self.refuse, self.rewrites, self.asked = set(refuse), list(rewrites), []

    async def __call__(self, name, gen, user, **kw):
        sent = json.loads(user)
        self.asked.append((name, sent))
        if name == "texts_theme_judge":
            return {"verdicts": [{"id": t["id"], "ok": t["text"] not in self.refuse, "why": "only about the murder, no betrayal"} for t in sent["texts"]]}, RESULT
        return {"text": self.rewrites.pop(0)}, RESULT


@pytest.fixture()
def models(monkeypatch, db_session):
    monkeypatch.setattr(TH, "story_of", lambda db, case: "He had an affair with the nanny and she betrayed him.")
    made = Models()
    monkeypatch.setattr(TH, "run_agent", made)
    return made


def test_unjudged_and_refused_drafts_remain_visible_but_block_release(db_session, review, models):  # noqa: F811
    first = TG.items(db_session, review, "en")
    assert {t["theme"] for t in TG.status(db_session, review, "en")["items"]} == {"unjudged"}
    assert [t["text"] for t in TG.status(db_session, review, "en")["items"]] == [t["text"] for t in first]
    models.refuse = {first[3]["text"]}
    asyncio.run(TH.judge(db_session, review, "en", object(), [{"id": f"{t['kind']}:{t['key']}", "kind": t["kind"], "text": t["text"]} for t in first]))
    items = {t["id"]: t for t in TG.status(db_session, review, "en")["items"]}
    assert items["cover_text:C1"]["theme"] == "refused" and items["cover_text:C1"]["text"] == first[3]["text"] and "betrayal" in items["cover_text:C1"]["withheld"]
    assert items["film_title:film"]["theme"] == "ok" and items["film_title:film"]["text"] == first[0]["text"]
    with pytest.raises(TG.TextError, match="not about the erotic"):
        TG.release(db_session, review, "en")


def test_a_text_is_judged_once(db_session, review, models):  # noqa: F811
    texts = [{"id": "film_title:film", "kind": "film_title", "text": TG.items(db_session, review, "en")[0]["text"]}]
    asyncio.run(TH.judge(db_session, review, "en", object(), texts))
    asyncio.run(TH.judge(db_session, review, "en", object(), texts))
    assert len(models.asked) == 1


def test_a_correction_of_the_owner_that_is_off_theme_is_refused_with_the_reason(db_session, review, models):  # noqa: F811
    models.refuse = {"عنوان تازه فقط درباره قتل"}
    saved = asyncio.run(TG.edit_checked(db_session, review, "en", "short_title", "C1", "عنوان تازه فقط درباره قتل", object()))
    draft = next(t for t in saved["items"] if t["id"] == "short_title:C1")
    assert draft["text"] == "عنوان تازه فقط درباره قتل" and draft["theme"] == "refused"
    with pytest.raises(TG.TextError, match="not about the erotic"):
        TG.release(db_session, review, "en")
    asyncio.run(TG.edit_checked(db_session, review, "en", "short_title", "C1", "عنوان تازه درباره خیانت", object()))
    assert next(t for t in TG.items(db_session, review, "en") if t["key"] == "C1" and t["kind"] == "short_title")["text"] == "عنوان تازه درباره خیانت"


def test_a_refused_text_is_written_again_until_the_judge_accepts_it(db_session, review, models):  # noqa: F811
    old = TG.items(db_session, review, "en")[3]["text"]
    models.refuse = {old, "متن دوم هنوز فقط درباره قتل است و خیانتی ندارد اصلا هیچ"}
    models.rewrites = ["متن دوم هنوز فقط درباره قتل است و خیانتی ندارد اصلا هیچ", "خیانت پنهان و هوس ممنوع در خانه همسایه با کلمات کافی برای جلد"]
    result = asyncio.run(TG.enforce(db_session, review, "en", object()))
    assert result["refused"] == 1 and result["rewritten"] == ["Short 1 cover text"] and result["failed"] == []
    assert next(t for t in TG.items(db_session, review, "en") if t["key"] == "C1" and t["kind"] == "cover_text")["text"].startswith("خیانت پنهان")
    assert [n for n, _ in models.asked].count("texts_theme_writer") == 2
    assert all(t["theme"] == "ok" for t in TG.status(db_session, review, "en")["items"])


def test_a_text_that_still_fails_after_every_try_stays_withheld_and_is_reported(db_session, review, models, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ai_config.covers_settings().theme_gate, "attempts", 2)
    old = TG.items(db_session, review, "en")[3]["text"]
    bad = "متن بد که باز هم فقط درباره قتل است و هیچ خیانتی ندارد برای جلد"
    models.refuse = {old, bad}
    models.rewrites = [bad, bad]
    result = asyncio.run(TG.enforce(db_session, review, "en", object()))
    assert result["failed"] == ["Short 1 cover text"] and result["rewritten"] == []
    item = next(t for t in TG.status(db_session, review, "en")["items"] if t["id"] == "cover_text:C1")
    assert item["theme"] == "refused" and item["text"] == old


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
    made, skipped = PG.make_covers(db_session, review, ["en"], {"long": 1, "C1": 2, "C2": 1, "C3": 2, "C4": 1, "C5": 2}, {1: "someone", 2: "someone"})
    assert made == 5 and calls == ["long", "C1", "C2", "C3", "C4", "C5"]
    assert skipped == [{"language": "en", "key": "C1", "reason": "the title does not fit its place even at the smallest size"}]


def test_releasing_the_texts_of_a_language_makes_its_covers_with_the_photographs_the_owner_already_chose(db_session, review, models, client, monkeypatch):  # noqa: F811
    from app.covers import photo_gate as PG
    from app.db.models import CoverPhotoApproval

    db_session.query(CoverPhotoApproval).delete()
    db_session.add(CoverPhotoApproval(case_id=review.id, approved_by="owner", photo_ids_json=json.dumps({"assignment": {"long": 7, "C1": 8}, "override": [8]})))
    db_session.commit()
    texts = TG.items(db_session, review, "en")
    TH._keep(db_session, review.id, "en", {TH._hash(t["text"]): {"ok": True, "why": ""} for t in texts if t["text"].strip()})
    made = []
    monkeypatch.setattr(PG, "owners_of_photos", lambda db, c, language: {7: "victim", 8: "victim"})
    monkeypatch.setattr(PG.V, "render", lambda db, c, language, key, **kw: made.append((language, key, kw["photo_asset_id"], kw["face_override"])) or [object()])
    done = client.post(f"/api/cases/{review.id}/texts/en/release", json={})
    assert done.status_code == 200 and done.json()["released"] is True and done.json()["covers"]["made"] == 2
    assert sorted(made) == [("en", "C1", 8, True), ("en", "long", 7, False)]
    db_session.query(CoverPhotoApproval).delete()
    db_session.commit()


def test_a_case_the_owner_took_out_of_the_rule_has_every_text_pass_without_a_judge(db_session, review, models, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ai_config.covers_settings().theme_gate, "exempt_case_ids", [review.id])
    first = [t for t in TG.items(db_session, review, "en") if t["text"].strip()]
    models.refuse = {t["text"] for t in first}
    verdicts = asyncio.run(TH.judge(db_session, review, "en", object(), [{"id": f"{t['kind']}:{t['key']}", "kind": t["kind"], "text": t["text"]} for t in first]))
    assert all(v["ok"] for v in verdicts.values()) and models.asked == [], "no judge is asked for a case outside the rule"
    assert {t["theme"] for t in TG.status(db_session, review, "en")["items"] if t["text"] or t["theme"] != "empty"} <= {"ok", "empty"}


def test_the_owners_direction_for_a_case_goes_to_the_judge_and_the_writer(db_session, review, models, monkeypatch):  # noqa: F811
    monkeypatch.setitem(ai_config.covers_settings().theme_gate.case_directions, review.id, "name the murder and the indicated abuse")
    item = [t for t in TG.items(db_session, review, "en") if t["text"].strip()][0]
    texts = [{"id": f"{item['kind']}:{item['key']}", "kind": item["kind"], "text": item["text"]}]
    models.refuse, models.rewrites = {item["text"]}, ["a new text"]
    asyncio.run(TH.judge(db_session, review, "en", object(), texts))
    asyncio.run(TH.rewrite(db_session, review, "en", object(), {**item, "label": "x"}, "off theme", [], {}))
    assert [sent["owner_direction"] for _, sent in models.asked] == ["name the murder and the indicated abuse"] * 2


def test_no_case_is_taken_out_of_the_theme_rule():
    """Owner decision 2026-12-01: the rule holds for every case (443, 444 and 445 were exempt before)."""
    assert ai_config.covers_settings().theme_gate.exempt_case_ids == []


def _publish_the_film_title(db, case, language="en"):
    from app.identity.titles import get_identity

    ident = get_identity(db, case.id, language)
    ident.published = True
    ident.published_title = ident.editorial_title
    db.commit()


def test_the_new_title_of_a_published_film_is_reported_not_written_and_the_other_texts_go_on(db_session, review, models):  # noqa: F811
    """Case 445's film title is published: enforce crashed on it (HTTP 500) and no other text was judged."""
    first = TG.items(db_session, review, "en")
    _publish_the_film_title(db_session, review)
    models.refuse = {first[0]["text"], first[3]["text"]}
    models.rewrites = ["عنوان تازه درباره خیانت پنهان و هوس ممنوع", "متن تازه جلد درباره خیانت پنهان و هوس ممنوع در خانه"]
    result = asyncio.run(TG.enforce(db_session, review, "en", object()))
    assert result["locked"] == [{"label": "Film title", "kind": "film_title", "key": "film", "old": first[0]["text"], "proposed": "عنوان تازه درباره خیانت پنهان و هوس ممنوع"}]
    assert result["rewritten"] == ["Short 1 cover text"] and result["failed"] == []
    from app.identity.titles import get_identity
    assert get_identity(db_session, review.id, "en").editorial_title == first[0]["text"]          # the published title is untouched


def test_a_published_title_changes_only_with_the_explicit_revision(db_session, review, models):  # noqa: F811
    from app.identity.titles import get_identity

    _publish_the_film_title(db_session, review)
    with pytest.raises(TG.TextLocked):
        asyncio.run(TG.edit_checked(db_session, review, "en", "film_title", "film", "عنوان تازه درباره خیانت", object()))
    asyncio.run(TG.edit_checked(db_session, review, "en", "film_title", "film", "عنوان تازه درباره خیانت", object(), revise=True))
    ident = get_identity(db_session, review.id, "en")
    assert ident.editorial_title == "عنوان تازه درباره خیانت" and ident.title_version == 2


def test_the_proposal_for_a_locked_title_is_kept_shown_beside_the_text_and_dropped_when_the_owner_writes_his_own(db_session, review, models):  # noqa: F811
    first = TG.items(db_session, review, "en")
    _publish_the_film_title(db_session, review)
    models.refuse = {first[0]["text"]}
    models.rewrites = ["عنوان پیشنهادی درباره خیانت پنهان و هوس ممنوع"]
    asyncio.run(TG.enforce(db_session, review, "en", object()))
    film = next(t for t in TG.status(db_session, review, "en")["items"] if t["id"] == "film_title:film")
    assert film["proposed"] == "عنوان پیشنهادی درباره خیانت پنهان و هوس ممنوع" and film["theme"] == "refused"
    asyncio.run(TG.edit_checked(db_session, review, "en", "film_title", "film", "عنوان خود مالک درباره خیانت", object(), revise=True))
    assert next(t for t in TG.status(db_session, review, "en")["items"] if t["id"] == "film_title:film")["proposed"] is None


def test_an_empty_text_is_written_by_enforce_like_a_refused_one(db_session, review, models):  # noqa: F811
    from app.db.models import ShortClip

    clip = db_session.query(ShortClip).filter_by(case_id=review.id, language="en", clip_key="C3").first()
    script = json.loads(clip.script_json)
    script["package"]["title"] = ""
    clip.script_json = json.dumps(script)
    db_session.commit()
    assert next(t for t in TG.items(db_session, review, "en") if t["kind"] == "short_title" and t["key"] == "C3")["text"] == ""
    models.rewrites = ["عنوان تازه کوتاه درباره خیانت پنهان"]
    result = asyncio.run(TG.enforce(db_session, review, "en", object()))
    assert result["rewritten"] == ["Short 3 title"] and result["failed"] == []
    assert next(t for t in TG.items(db_session, review, "en") if t["kind"] == "short_title" and t["key"] == "C3")["text"] == "عنوان تازه کوتاه درباره خیانت پنهان"
