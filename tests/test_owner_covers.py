"""The covers the owner hands to the app: the check of the file, the stored version, the route and what a publication does without one (owner order 2026-12-10)."""

from __future__ import annotations

import io
import json
from uuid import uuid4

import pytest
from PIL import Image

from app.covers import owner_supply as OS
from app.covers import variants as V
from app.db.models import Case, CoverVariant
from app.documentary import storage


@pytest.fixture()
def case(db_session, monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "case_dir", lambda case_id: tmp_path / "cases" / str(case_id))
    row = Case(canonical_title="Owner covers", slug=f"oc-{uuid4().hex[:8]}", language="en")
    db_session.add(row)
    db_session.commit()
    yield row
    db_session.query(CoverVariant).filter_by(case_id=row.id).delete()
    db_session.commit()


def image(size=(1365, 768), fmt="PNG", color=(30, 60, 90), noise=False) -> bytes:
    picture = Image.new("RGB", size, color)
    if noise:
        import random

        random.seed(1)
        picture.putdata([(random.randrange(256), random.randrange(256), random.randrange(256)) for _ in range(size[0] * size[1])])
    out = io.BytesIO()
    picture.save(out, fmt)
    return out.getvalue()


def test_a_16_by_9_picture_becomes_the_approved_film_cover_as_a_jpeg_under_the_case_folder(db_session, case):
    row = OS.supply(db_session, case, "de", "long", image(), "cover.png")
    assert (row.status, row.shape, row.version, row.approved_by, row.width, row.height) == ("approved", "film", 1, "owner", 1365, 768)
    path = storage.resolve(row.file_path)
    assert path.name == "owner_long_film_v1.jpg" and path.parent.name == "de" and Image.open(path).format == "JPEG"
    assert json.loads(row.evidence_json) == {"source": "owner-supplied file", "original_name": "cover.png", "original_format": "PNG", "original_bytes": len(image())}
    assert V.approved_cover(db_session, case.id, "de", "long").id == row.id and V.file_of_ref(db_session, f"film:{row.id}") == path


def test_a_newer_cover_becomes_the_approved_one_and_the_older_is_superseded_with_its_file(db_session, case):
    first = OS.supply(db_session, case, "en", "long", image())
    second = OS.supply(db_session, case, "en", "long", image(color=(90, 30, 30)))
    db_session.refresh(first)
    assert (first.status, second.status, second.version) == ("superseded", "approved", 2)
    assert storage.resolve(first.file_path).is_file() and V.approved_cover(db_session, case.id, "en", "long").id == second.id


def test_a_short_gets_a_9_by_16_reel_cover_and_another_language_or_key_is_not_touched(db_session, case):
    long = OS.supply(db_session, case, "en", "long", image())
    reel = OS.supply(db_session, case, "en", "C1", image((1080, 1920)))
    assert (reel.shape, reel.cover_key) == ("reel", "C1") and V.approved_cover(db_session, case.id, "en", "C1").id == reel.id
    assert V.approved_cover(db_session, case.id, "en", "C2") is None and V.approved_cover(db_session, case.id, "de", "long") is None
    db_session.refresh(long)
    assert long.status == "approved"


@pytest.mark.parametrize("data, key, language, reason", [
    (b"not an image", "long", "en", "not_an_image"),
    (image(fmt="BMP"), "long", "en", "wrong_format"),
    (image((1000, 1000)), "long", "en", "wrong_shape"),
    (image((1920, 1080)), "C1", "en", "wrong_shape"),
    (image((640, 360)), "long", "en", "too_small"),
    (image(), "long", "xx", "unknown_language"),
    (image(), "C9", "en", "unknown_key"),
    (image(), "long", "fa", "unknown_language"),
])
def test_a_file_the_specification_refuses_is_refused_with_its_reason_and_nothing_is_stored(db_session, case, data, key, language, reason):
    with pytest.raises(OS.SupplyError) as error:
        OS.supply(db_session, case, language, key, data)
    assert error.value.reason == reason and db_session.query(CoverVariant).filter_by(case_id=case.id).count() == 0


def test_a_heavy_picture_is_saved_within_the_byte_limit_by_a_lower_quality_never_by_cropping(db_session, case):
    row = OS.supply(db_session, case, "en", "long", image((1920, 1080), noise=True))
    path = storage.resolve(row.file_path)
    assert path.stat().st_size <= 2_000_000 and (row.width, row.height) == (1920, 1080) and Image.open(path).size == (1920, 1080)


def test_a_picture_that_does_not_fit_even_at_the_lowest_quality_is_refused(db_session, case, monkeypatch):
    from app.core.ai_config import ai_config

    monkeypatch.setattr(ai_config.covers_settings().owner_supply.long, "max_bytes", 1000)
    with pytest.raises(OS.SupplyError) as error:
        OS.supply(db_session, case, "en", "long", image((1920, 1080), noise=True))
    assert error.value.reason == "too_heavy" and not list((storage.case_dir(case.id) / "covers" / "en").glob("*.jpg"))


def test_the_route_stores_the_upload_and_the_overview_and_the_image_show_it(db_session, case, client, monkeypatch):
    from app.core import files

    monkeypatch.setattr(files, "is_allowed", lambda path: True)
    files = {"file": ("cover.png", image(), "image/png")}
    done = client.post(f"/api/cases/{case.id}/covers/es/long", files=files)
    assert done.status_code == 200 and done.json()["cover"]["version"] == 1 and done.json()["youtube"] is None
    overview = client.get(f"/api/cases/{case.id}/covers").json()
    es = next(l for l in overview["languages"] if l["language"] == "es")
    assert es["covers"][0]["approved"]["id"] == done.json()["cover"]["id"] and es["covers"][1]["approved"] is None
    assert client.get(done.json()["cover"]["image_url"]).headers["content-type"] == "image/jpeg"
    assert "fa" not in [l["language"] for l in overview["languages"]]


def test_the_route_refuses_a_wrong_file_with_a_reason_and_an_unknown_key_with_404(db_session, case, client):
    bad = client.post(f"/api/cases/{case.id}/covers/en/long", files={"file": ("c.png", image((1000, 1000)), "image/png")})
    assert bad.status_code == 422 and bad.json()["detail"]["reason"] == "wrong_shape"
    assert client.post(f"/api/cases/{case.id}/covers/en/C7", files={"file": ("c.png", image(), "image/png")}).status_code == 404
    assert client.post("/api/cases/0/covers/en/long", files={"file": ("c.png", image(), "image/png")}).status_code == 404


def test_replace_on_youtube_puts_the_new_cover_on_the_published_video_and_says_when_there_is_none(db_session, case, client, monkeypatch):
    from app.db.models import Publication

    files = {"file": ("cover.png", image(), "image/png")}
    none = client.post(f"/api/cases/{case.id}/covers/en/long", files=files, data={"replace_on_youtube": "true"}).json()
    assert none["youtube"] == {"replaced": False, "reason": "no published YouTube video for this cover"}
    pub = Publication(case_id=case.id, language="en", platform="youtube", kind="film", asset_key="V1", status="published")
    db_session.add(pub)
    db_session.commit()
    seen = []

    class Uploader:
        async def replace_thumbnail(self, publication_id):
            seen.append(publication_id)

    monkeypatch.setattr("app.youtube_publishing.api.uploader_for", lambda db, publication_id: Uploader())
    done = client.post(f"/api/cases/{case.id}/covers/en/long", files=files, data={"replace_on_youtube": "true"}).json()
    assert done["youtube"] == {"publication_id": pub.id, "replaced": True} and seen == [pub.id]
    db_session.delete(pub)
    db_session.commit()


def test_a_publication_without_an_owner_cover_has_no_cover_reference_and_is_not_approvable(db_session, case):
    from app.publishing.registry import PublicationRegistry

    registry = PublicationRegistry(db_session)
    assert registry._cover(case.id, "en", "long") == (None, None, "none", "The owner has not handed over this cover yet.")
    row = OS.supply(db_session, case, "en", "long", image())
    ref, digest, state, problem = registry._cover(case.id, "en", "long")
    assert (ref, state, problem) == (f"film:{row.id}", "approved", None) and digest
