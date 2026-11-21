"""The cover review routes: the covers of a language with their titles, the owner's change of a title, skipping a cover, and the picture of a cover that is approved in the three-shape review.
No route makes a scene picture, a preview or an approval of an old-style cover any more."""

import pytest
from test_host import _plan_story

from app.core.ai_config import ai_config
from app.db.models import CoverProposal, CoverVariant

TITLE = "The open door that nobody ever closed again"


@pytest.fixture()
def covers(db_session, client):
    case, _, _ = _plan_story(db_session)
    for key in ("long", "C1"):
        db_session.add(CoverProposal(case_id=case.id, language="en", cover_key=key, kind="long" if key == "long" else "short", status="open", title=TITLE, scene_prompt="", reason="from the creative pack"))
    db_session.commit()
    yield case, client
    db_session.query(CoverVariant).filter_by(case_id=case.id).delete()
    db_session.commit()


def url(case, *parts):
    return "/".join(["/api/cases/", str(case.id), "covers", *parts]).replace("//", "/")


def test_the_summary_counts_every_language_against_one_film_cover_and_five_shorts(covers):
    case, client = covers
    out = client.get(url(case, "summary")).json()
    assert out["expected_per_language"] == 6 and out["languages"]["en"]["open"] == 2 and out["languages"]["en"]["missing"] == 4
    assert out["languages"]["de"]["missing"] == 6 and set(out["languages"]) == set(ai_config.covers_settings().themes)


def test_a_language_shows_its_covers_and_no_picture_before_one_is_approved(covers):
    case, client = covers
    out = client.get(url(case, "en")).json()
    assert [c["key"] for c in out["covers"]] == ["long", "C1"] and out["covers"][0]["approved_url"] is None and out["covers"][0]["preview_url"] is None
    assert "costs" not in out and out["safe_zones"] == "to_test" and client.get(url(case, "xx")).status_code == 404


def test_the_owner_changes_a_title_into_a_newer_version_and_a_title_of_the_wrong_length_is_refused(covers):
    case, client = covers
    changed = client.put(url(case, "en", "C1"), json={"title": "Who opened it first that night and why nobody said"}).json()
    assert changed["version"] == 2 and changed["source"] == "owner" and changed["title"] == "Who opened it first that night and why nobody said"
    assert client.put(url(case, "en", "C1"), json={"title": " ".join(["word"] * 19)}).status_code == 422


def test_a_cover_can_be_skipped(covers):
    case, client = covers
    assert client.post(url(case, "en", "C1", "skip")).json()["status"] == "skipped"
    assert client.get(url(case, "en")).json()["covers"][1]["status"] == "skipped"


def test_the_picture_of_a_cover_is_the_approved_three_shape_cover_and_nothing_else(covers, db_session, tmp_path):
    from PIL import Image

    case, client = covers
    picture = tmp_path / "film.jpg"
    Image.new("RGB", (64, 36), (30, 60, 90)).save(picture)
    proposal = db_session.query(CoverProposal).filter_by(case_id=case.id, cover_key="long").one()
    variant = CoverVariant(case_id=case.id, language="en", cover_key="long", shape="film", version=1, status="approved", proposal_id=proposal.id, title=TITLE, highlight="door", subject_name="",
                           file_path=str(picture), file_hash="h", width=1920, height=1080, elements_json="{}", problems_json="[]", evidence_json="{}")
    db_session.add(variant)
    db_session.commit()
    assert client.get(url(case, "en")).json()["covers"][0]["approved_url"] == f"/api/cover-variants/{variant.id}/image"
    for old in ("image", "preview", "approve"):
        assert client.post(url(case, "en", "long", old)).status_code in (404, 405)
