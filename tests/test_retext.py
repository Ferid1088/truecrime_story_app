"""A film cover drawn again with a new text: the stored inputs of the live version are reused, only the text changes (owner order 2026-12-10)."""

import json

import numpy as np
import pytest
from PIL import Image, ImageDraw
from test_host import _plan_story

from app.covers import retext as RT
from app.covers import triptych as T
from app.covers import variants as V
from app.db.models import CoverProposal, CoverVariant
from app.documentary import storage


@pytest.fixture
def live(db_session, tmp_path, monkeypatch):
    case, _, _ = _plan_story(db_session)
    plate = Image.new("RGB", (1920, 1080), (60, 38, 20))
    ImageDraw.Draw(plate).ellipse((880, 300, 980, 420), fill=(200, 160, 130))
    plate.save(tmp_path / "plate.png")
    monkeypatch.setattr(T.AV, "host_face", lambda image: (880.0, 300.0, 100.0, 120.0))
    monkeypatch.setattr(RT, "_plate", lambda evidence: tmp_path / "plate.png")
    monkeypatch.setattr(RT.SV, "covers_dir", lambda case_id, language: tmp_path)
    monkeypatch.setattr(storage, "rel", lambda path: str(path))
    monkeypatch.setitem(T.settings()["approval"], "auto_approve_upload_shapes", False)
    old_proposal = CoverProposal(case_id=case.id, language="en", cover_key="long", kind="long", version=1, status="open", title="The open door nobody closed again", scene_prompt="", reason="t")
    new_proposal = CoverProposal(case_id=case.id, language="en", cover_key="long", kind="long", version=2, status="open", source="owner", title="Her Husband's Secret Affair", scene_prompt="", reason="t")
    db_session.add_all([old_proposal, new_proposal])
    db_session.commit()
    logo = storage.ROOT / RT.ai_config.channels["en"].logo
    old = T.compose_set("en", old_proposal.title, tmp_path / "plate.png", logo, highlight="closed", subject="Someone", shapes=("film",), seed=f"{case.id}-en-long")["film"]
    path = tmp_path / "old.jpg"
    old["image"].save(path, "JPEG", quality=92, optimize=True)
    row = CoverVariant(case_id=case.id, language="en", cover_key="long", shape="film", version=1, status="approved", proposal_id=old_proposal.id, title=old_proposal.title, highlight="closed", subject_name="Someone",
                       file_path=str(path), file_hash="x", width=1920, height=1080, elements_json=json.dumps(old["elements"]), problems_json="[]", evidence_json=json.dumps({"plate": "plate.png"}), approved_by="owner")
    db_session.add(row)
    db_session.commit()
    return case, row, old


def test_only_the_text_changes_the_picture_outside_the_title_stays_the_same_and_the_new_version_is_approved_instead_of_the_old(live, db_session):
    case, row, old = live
    new = RT.retext(db_session, row.id, "Her Husband's Secret Affair")
    made = Image.open(new.file_path)
    box = json.loads(new.elements_json)
    diff = RT.pixel_difference(Image.open(row.file_path), made, old["elements"], box, margin=T.settings()["retext"]["keep_margin"])
    assert diff["max_difference"] <= 30 and new.title == "Her Husband's Secret Affair" and new.subject_name == "Someone"
    assert new.version == 2 and new.status == "approved" and json.loads(new.evidence_json)["retext_of"] == row.id and json.loads(new.evidence_json)["paid_calls"] == 0
    db_session.refresh(row)
    assert row.status == "superseded"
    assert not np.array_equal(np.asarray(old["image"]), np.asarray(made))


def test_a_text_that_is_not_the_current_proposal_a_wrong_cover_or_a_changed_plate_is_refused(live, db_session, monkeypatch):
    case, row, _ = live
    with pytest.raises(RT.RetextError) as no_proposal:
        RT.retext(db_session, row.id, "A text nobody proposed")
    assert no_proposal.value.reason == "no_proposal"
    row.shape = "reel"
    with pytest.raises(RT.RetextError):
        RT.retext(db_session, row.id, "Her Husband's Secret Affair")
    row.shape = "film"
    monkeypatch.undo()
    with pytest.raises(RT.RetextError) as no_plate:
        RT.retext(db_session, row.id, "Her Husband's Secret Affair")
    assert no_plate.value.reason == "no_plate"


def test_the_final_texts_of_a_film_are_checked_for_discouraged_words_names_in_the_cover_guilt_in_an_open_case_and_the_limits(db_session):
    from app.covers import title_refresh as TRF

    case, _, _ = _plan_story(db_session)
    case.resolution_status, case.people_json = "UNSOLVED", json.dumps(["Anna Berg"])
    ok = TRF.problems_of(case, "en", "Anna Berg: A Betrayal Behind the Wall", "A Betrayal Behind the Wall", "A hidden affair.", ["Anna Berg", "true crime documentary"])
    assert ok == []
    bad = TRF.problems_of(case, "en", "x" * 101, "Anna Berg Was Raped At Home Today", "Her killer was never found.", ["Anna Berg murder case"])
    text = " | ".join(bad)
    assert "discouraged word(s) raped" in text and "names anna, berg" in text and "title has 101 characters" in text and "a cover title has 3 to 6" in text
    assert "states guilt" in text and any(p.startswith("description") for p in bad) and any(p.startswith("tag ") for p in bad)


def test_the_call_to_action_loses_the_old_film_title_and_the_caption_is_narrative_notice_and_call(db_session):
    from app.covers import title_refresh as TRF

    old = "Seht euch die Dokumentation „Zwei Jahre verborgen: Das Geheimnis“ hier an."
    assert TRF.call_to_action(old, ["Zwei Jahre verborgen: Das Geheimnis"], "Crystal Curthoys: Verrat hinter einer Kellerwand") == "Seht euch die Dokumentation „Crystal Curthoys: Verrat hinter einer Kellerwand“ hier an."
    assert TRF.call_to_action("Regardez « Le secret sous l’escalier : cachée » sur Pistes.", [], "Nouveau titre complet") == "Regardez « Nouveau titre complet » sur Pistes."
    assert TRF.call_to_action("Watch the full documentary here on ClueVera.", ["Old"], "New title here") == "Watch the full documentary here on ClueVera."
    caption = TRF.caption_of("en", "Hook.\nMore.", "Watch the film.")
    assert caption == "Hook.\n\nMore.\n\nThis documentary uses AI-assisted narration.\n\nWatch the film."


def test_tags_with_an_error_are_never_approved_and_a_good_list_becomes_the_approved_set(db_session):
    from app.covers import title_refresh as TRF
    from app.tags import service as TS
    from app.tags import validate as V

    case, _, _ = _plan_story(db_session)
    made = {"tags": [V.Tag("Anna Berg", "identity", [])], "report": {"ok": True, "char_count": 9, "issues": []}, "fixes": [], "warnings": [], "fingerprint": "f", "model": "m"}
    row = TRF.store_tags(db_session, case, "en", made)
    assert row.approval == "approved" and TS.approved(db_session, case.id, "en") == ["Anna Berg"]
    with pytest.raises(ValueError):
        TRF.store_tags(db_session, case, "en", {**made, "report": {"ok": False, "char_count": 9, "issues": [{"severity": "error", "message": "bad"}]}})


def test_what_changed_in_the_host_since_the_live_cover_was_drawn_is_not_taken_over_only_the_title_zone_is_new(live, db_session, monkeypatch, tmp_path):
    case, row, old = live
    other = Image.new("RGB", (1920, 1080), (70, 38, 20))
    ImageDraw.Draw(other).ellipse((880, 300, 980, 420), fill=(200, 160, 130))
    other.save(tmp_path / "other.png")
    monkeypatch.setattr(RT, "_plate", lambda evidence: tmp_path / "other.png")
    new = RT.retext(db_session, row.id, "Her Husband's Secret Affair")
    margin = T.settings()["retext"]["keep_margin"]
    diff = RT.pixel_difference(Image.open(row.file_path), Image.open(new.file_path), old["elements"], json.loads(new.elements_json), margin=margin)
    assert diff["max_difference"] <= 30 and json.loads(new.evidence_json)["pixels_taken_from_the_live_cover"] > 100000
