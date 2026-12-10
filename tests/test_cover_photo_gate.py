"""The owner's "I'm finished" with the cover photographs: refused while no photograph is approved, recorded with the approved photographs, then every cover that has a text is made with them in turn
(a cover that cannot be made is reported, never hidden), and it can be opened again."""

import uuid

from test_host import _plan_story

from app.covers import photo_gate as PG
from app.covers import variants as V
from app.db.models import CoverPhotoApproval, CoverProposal, VisualAsset


def _cover(db, case, language, key):
    db.add(CoverProposal(case_id=case.id, language=language, cover_key=key, kind="long" if key == "long" else "short", version=1, source="agent", status="open", title="a cover text of eight words or more here",
                         scene_prompt="", validation_json="{}"))


def test_finishing_needs_an_approved_photograph_and_records_the_approved_ones(db_session, client, monkeypatch):
    case, _, _ = _plan_story(db_session)
    db_session.query(CoverPhotoApproval).delete()
    db_session.commit()
    monkeypatch.setattr(PG, "owners_of_photos", lambda db, c, language: {})
    refused = client.post(f"/api/cases/{case.id}/cover-photos/finished", json={"assignment": {}})
    assert refused.status_code == 409 and "at least one cover" in refused.json()["detail"] and client.get(f"/api/cases/{case.id}/cover-photos/finished").json()["finished"] is False


def test_finishing_makes_each_cover_with_the_photograph_the_owner_chose_for_it_and_reports_what_it_could_not(db_session, client, monkeypatch):
    case, _, _ = _plan_story(db_session)
    db_session.query(CoverPhotoApproval).delete()
    for key in ("long", "C1", "C2"):
        _cover(db_session, case, "en", key)
    db_session.commit()
    used = []

    def render(db, c, language, key, **kw):
        if key == "C1":
            raise V.VariantError("plate_missing", "no host picture")
        used.append((language, key, kw["photo_asset_id"], kw["subject_entity"]))
        return [object()]

    monkeypatch.setattr(PG, "owners_of_photos", lambda db, c, language: {11: "victim", 22: "victim", 33: "other"})
    monkeypatch.setattr(V, "render", render)

    class Asset:
        def __init__(self, key):
            self.asset_code = f"VIS_{key}"

    real_get = db_session.get
    monkeypatch.setattr(db_session, "get", lambda model, key: Asset(key) if model.__name__ == "VisualAsset" else real_get(model, key))

    async def passed(db, c, asset):
        return {"faces": 1, "face_is": "female", "ok": True, "why": ""}

    monkeypatch.setattr(PG.FR, "inspect", passed)
    done = client.post(f"/api/cases/{case.id}/cover-photos/finished", json={"approved_by": "owner", "assignment": {"long": 11, "C1": 22}})
    body = done.json()
    assert done.status_code == 200 and body["finished"] is True and body["assignment"] == {"long": 11, "C1": 22} and body["photo_ids"] == [11, 22] and body["made"] == 1
    assert used == [("en", "long", 11, "victim")]
    assert body["skipped"] == [{"language": "en", "key": "C1", "reason": "plate_missing"}, {"language": "en", "key": "C2", "reason": "no_photo_chosen"}]          # no photograph chosen: not made, and said so
    assert client.delete(f"/api/cases/{case.id}/cover-photos/finished").json()["finished"] is False
    assert client.get("/api/cases/999999/cover-photos/finished").status_code == 404 and uuid.uuid4()


def test_a_photograph_that_is_not_an_approved_one_or_fails_the_face_rule_is_refused(db_session, client, monkeypatch):
    case, _, _ = _plan_story(db_session)
    db_session.query(CoverPhotoApproval).delete()
    db_session.commit()
    monkeypatch.setattr(PG, "owners_of_photos", lambda db, c, language: {11: "victim"})
    foreign = client.post(f"/api/cases/{case.id}/cover-photos/finished", json={"assignment": {"long": 99}})
    unknown = client.post(f"/api/cases/{case.id}/cover-photos/finished", json={"assignment": {"C9": 11}})
    assert [r.status_code for r in (foreign, unknown)] == [409, 409] and "not approved photographs" in foreign.json()["detail"] and "Unknown covers" in unknown.json()["detail"]

    row = VisualAsset(case_id=case.id, asset_code="VIS_GATE_CROWD", asset_type="image", entities_json="[]", asset_role="portrait", story_functions_json="[]", provider="test", rights_status="open",
                      verification_status="verified", reveals_json="[]", has_original_audio=False, human_override=False, local_path="x.jpg", sha256="c" * 64)
    db_session.add(row)
    db_session.commit()
    monkeypatch.setattr(PG, "owners_of_photos", lambda db, c, language: {row.id: "victim"})

    async def crowd(db, c, asset):
        return {"faces": 2, "face_is": "female", "ok": False, "why": "two faces"}

    monkeypatch.setattr(PG.FR, "inspect", crowd)
    refused = client.post(f"/api/cases/{case.id}/cover-photos/finished", json={"assignment": {"long": row.id}})
    assert refused.status_code == 409 and "exactly one face" in refused.json()["detail"]
    assert client.get(f"/api/cases/{case.id}/cover-photos/finished").json()["finished"] is False
    db_session.delete(row)
    db_session.commit()


def test_the_owner_may_choose_a_photograph_that_breaks_the_face_rule_and_the_cover_is_made_with_it(db_session, client, monkeypatch):
    case, _, _ = _plan_story(db_session)
    db_session.query(CoverPhotoApproval).delete()
    _cover(db_session, case, "en", "long")
    row = VisualAsset(case_id=case.id, asset_code="VIS_GATE_FAMILY", asset_type="image", entities_json="[]", asset_role="portrait", story_functions_json="[]", provider="test", rights_status="open",
                      verification_status="verified", reveals_json="[]", has_original_audio=False, human_override=False, local_path="x.jpg", sha256="d" * 64)
    db_session.add(row)
    db_session.commit()
    monkeypatch.setattr(PG, "owners_of_photos", lambda db, c, language: {row.id: "victim"})
    made = []

    def render(db, c, language, key, **kw):
        made.append((language, key, kw["photo_asset_id"], kw["face_override"]))
        return [object()]

    monkeypatch.setattr(V, "render", render)

    async def crowd(db, c, asset):
        return {"faces": 3, "face_is": "unclear", "ok": False, "why": "a family"}

    monkeypatch.setattr(PG.FR, "inspect", crowd)
    chosen = client.post(f"/api/cases/{case.id}/cover-photos/finished", json={"assignment": {"long": row.id}, "override": [row.id]})
    assert chosen.status_code == 200 and chosen.json()["override"] == [row.id] and made == [("en", "long", row.id, True)]
    assert client.get(f"/api/cases/{case.id}/cover-photos/finished").json()["assignment"] == {"long": row.id}
    db_session.delete(row)
    db_session.commit()


def test_the_app_chooses_photographs_with_a_woman_on_them_itself_and_never_replaces_the_owners_choice(db_session, monkeypatch):
    import asyncio

    case, _, _ = _plan_story(db_session)
    db_session.query(CoverPhotoApproval).filter_by(case_id=case.id).delete()
    db_session.commit()

    class Asset:
        def __init__(self, key):
            self.id = key

    monkeypatch.setattr(PG, "approved_photos", lambda db, c, language: ("victim", [1, 2, 3]))
    real_get = db_session.get
    monkeypatch.setattr(db_session, "get", lambda model, key: Asset(key) if model.__name__ == "VisualAsset" else real_get(model, key))
    seen = {1: {"female_faces": 2, "ok": False}, 2: {"female_faces": 1, "ok": True}, 3: {"female_faces": 0, "ok": False}}

    async def inspect_all(db, c, assets):
        return {a.id: seen[a.id] for a in assets}

    monkeypatch.setattr(PG.FR, "inspect_all", inspect_all)
    done = asyncio.run(PG.choose_automatically(db_session, case))
    assert done["assignment"] == {"long": 2, "C1": 1, "C2": 2}          # the one-woman photograph first; the one without a woman never
    assert done["override"] == [1] and "owner's rule" in done["approved_by"]
    assert asyncio.run(PG.choose_automatically(db_session, case)) is None          # a choice that exists stays


def test_a_title_that_does_not_fit_is_wrapped_at_the_layout_minimum_and_never_made_smaller():
    from app.covers import triptych as T

    words = ("a very long hook that needs many small words to say what it is about " * 3).split()
    font, lines, size = T._wrap(words, "en", 600, 60)
    assert size == 60 and len(lines) > 3 and " ".join(lines).split() == words
    assert all(T.TY.text_width(line, font, "en") <= 600 or " " not in line for line in lines)


def _photo(db, case, key, flagged=False, entity=None):
    row = VisualAsset(case_id=case.id, asset_code=f"VIS_{uuid.uuid4().hex[:8]}", asset_type="photo", entities_json="[]", asset_role="portrait", story_functions_json="[]", provider="test", rights_status="open",
                      verification_status="verified", reveals_json="[]", has_original_audio=False, human_override=False, local_path="x.jpg", sha256=uuid.uuid4().hex, spec_json="{}", cover_photo=flagged, entity_key=entity)
    db.add(row)
    db.commit()
    return row


def _people_of_a_mislabelled_case(db, monkeypatch, case):
    """Case 448's shape: the victim has three photographs and one more that the owner flagged under a lawyer's entity; the flagged lawyer entity is the most "important" person by the review's own count."""
    best, other, wrong, flagged = (_photo(db, case, "x"), _photo(db, case, "x"), _photo(db, case, "x", True, "Tom Little KC"), _photo(db, case, "x", True, "Tom Little"))
    listing = lambda row: {"asset_id": row.id, "authorized": True, "why": "test"}  # noqa: E731
    people = [{"entity_key": "Tom Little", "name": "Tom Little", "photos": [listing(flagged)]},
              {"entity_key": "Tom Little KC", "name": "Tom Little Kc", "photos": [listing(wrong)]},
              {"entity_key": "sarah_mayhew", "name": "Sarah Mayhew", "photos": [listing(best), listing(other), listing(wrong)]},
              {"entity_key": "steven_sansom", "name": "Steven Sansom", "photos": []}]
    monkeypatch.setattr(V, "subject_candidates", lambda db, c, language: [dict(p) for p in people])
    monkeypatch.setattr(PG, "entries_of", lambda db, c: [{"name": "Sarah Mayhew", "role": "victim", "reveal": 2, "tokens": set()}, {"name": "Steven Sansom", "role": "culprit", "reveal": 6, "tokens": set()}])
    return best, other, wrong, flagged


def test_the_cover_subject_is_the_victim_even_when_a_mislabelled_entity_has_the_owner_flagged_photographs(db_session, monkeypatch):
    case, _, _ = _plan_story(db_session)
    best, other, wrong, flagged = _people_of_a_mislabelled_case(db_session, monkeypatch, case)

    key, ids = PG.approved_photos(db_session, case, "en")

    assert key == "sarah_mayhew" and ids == [best.id, other.id]          # not "Tom Little", and not the flagged photograph that carries another person's entity


def test_the_photograph_owners_put_the_victims_photographs_with_the_victim(db_session, monkeypatch):
    case, _, _ = _plan_story(db_session)
    best, other, wrong, flagged = _people_of_a_mislabelled_case(db_session, monkeypatch, case)

    owners = PG.owners_of_photos(db_session, case, "en")

    assert owners[best.id] == owners[other.id] == "sarah_mayhew" and owners[wrong.id] == "Tom Little KC"


def test_no_cover_subject_is_chosen_when_the_victim_is_not_among_the_people_with_photographs(db_session, monkeypatch):
    case, _, _ = _plan_story(db_session)
    _people_of_a_mislabelled_case(db_session, monkeypatch, case)
    monkeypatch.setattr(PG, "entries_of", lambda db, c: [{"name": "Nobody Known", "role": "victim", "reveal": 2, "tokens": set()}])

    assert PG.approved_photos(db_session, case, "en") == (None, [])
