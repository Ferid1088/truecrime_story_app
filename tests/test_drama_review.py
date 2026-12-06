"""The voice review of an audio drama in the app: the lines of a drama version are the blocks, the dry takes the studio made are take 1 (nothing is voiced again), a correction is one
new take of one line, a ticked take puts its words into the screenplay, and the mix runs only on the takes the owner finished the review with. The voice is a fake: nothing is paid."""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path

import pytest
from audiodrama_support import FIXTURE, SAMPLE_PLAN, FakeSounds, FakeVoices, install_test_pool

from app.audiodrama.production import ApprovalRequired, DramaProduction
from app.audiodrama.store import plan_from_dict, save_plan
from app.audiodrama.studio import SoundStudio, TakeStudio
from app.core.ai_config import ai_config
from app.db.models import (
    Case,
    StoryVersion,
    VoiceBlock,
    VoiceBlockTake,
    VoiceBlockWord,
    VoiceReview,
)
from app.documentary.block_review import drama_review as DR
from app.documentary.block_review import service as S

V = "/api/documentary/versions/{}/drama-voice-review"
TEXT = FIXTURE.read_text(encoding="utf-8").split("پایانِ بخش اول")[0]


@pytest.fixture(autouse=True)
def test_pool(monkeypatch):
    install_test_pool(monkeypatch)


@pytest.fixture
def drama(db_session, tmp_path, monkeypatch):
    voices = FakeVoices()
    monkeypatch.setattr(DR, "studio", lambda: TakeStudio(tmp_path, voices))
    name = uuid.uuid4().hex[:8]
    case = Case(canonical_title=f"Drama review case {name}", slug=f"drama-review-{name}", language="en")
    db_session.add(case)
    db_session.commit()
    version = StoryVersion(case_id=case.id, version=1, kind=DR.DRAMA, language="fa", narrative_angle="drama", story_text=TEXT, engagement_score=0.0, status="ready")
    db_session.add(version)
    db_session.commit()
    script = DR.script_of(version)
    asyncio.run(DramaProduction(tmp_path, TakeStudio(tmp_path, voices), SoundStudio(tmp_path, FakeSounds())).voice_all(script, {}))          # the dry takes the studio made
    paid = len(voices.requests)
    yield db_session, case, version, voices, paid, tmp_path
    review = S.get_review(db_session, version, DR.DRAMA)
    if review is not None:
        for block in db_session.query(VoiceBlock).filter_by(review_id=review.id).all():          # the deleted lines too
            db_session.query(VoiceBlockTake).filter_by(block_pk=block.id).delete()
            db_session.query(VoiceBlockWord).filter_by(block_pk=block.id).delete()
        db_session.query(VoiceBlock).filter_by(review_id=review.id).delete()
        db_session.query(VoiceReview).filter_by(id=review.id).delete()
        db_session.commit()


def test_the_review_registers_the_dry_takes_as_take_one_without_voicing_anything_and_once(drama):
    db, _, version, voices, paid, _ = drama
    review = DR.open_review(db, version)
    blocks = S.blocks_of(db, review)
    assert review.kind == "drama" and [b.block_id for b in blocks] == ["L001", "L002", "L003", "L004", "L005"]
    assert all(S.active_take(db, b).source == "original" and S.active_take(db, b).duration_s for b in blocks)
    assert DR.open_review(db, version).id == review.id and len(voices.requests) == paid


def test_a_block_shows_who_speaks_in_which_tone_and_whether_the_line_is_cut_off(drama):
    db, _, version, *_ = drama
    extras = DR.extras_for(db, version)
    assert extras["L004"]["role"] == "اپراتور" and extras["L003"]["interrupted"] is True and extras["L001"]["narrator"] is True and extras["L003"]["tone"]


def test_a_review_is_only_for_a_drama_version_in_a_review_language(drama, monkeypatch):
    db, _, version, *_ = drama
    monkeypatch.setattr(ai_config.audiodrama_settings(), "review_languages", [])
    with pytest.raises(S.ReviewError, match="only for a drama version"):
        DR.open_review(db, version)


def test_a_corrected_line_is_voiced_alone_ticked_and_its_words_stand_in_the_screenplay_at_the_right_line(drama):
    db, _, version, voices, paid, _ = drama
    review = DR.open_review(db, version)
    DR.edit_fields(db, review, "L005", {"text": "تازه‌ترین حرف."})
    row = asyncio.run(S.send_block(db, review, "L005"))
    block = S.block_of(db, review, "L005")
    assert len(voices.requests) == paid + 1 and row.take_no == 2 and row.active and row.characters == len("تازه‌ترین حرف.") and row.cost_eur > 0
    assert [t.active for t in S.takes_of(db, block)] == [False, True] and block.voice_text == "تازه‌ترین حرف."
    assert "تازه‌ترین حرف." in version.story_text and DR.lines_of(db, version)[4].text == "تازه‌ترین حرف." and [x.id for x in DR.lines_of(db, version)] == ["L001", "L002", "L003", "L004", "L005"]
    S.activate(db, review, "L005", 1)
    assert "تازه‌ترین حرف." not in version.story_text and DR.lines_of(db, version)[4].text == S.takes_of(db, block)[0].text_sent


def test_a_line_whose_words_stand_twice_is_replaced_where_it_is_and_not_at_its_twin(drama):
    db, _, version, _, _, tmp_path = drama
    version.story_text = TEXT + "\nمرد سگ‌گردان  «تند»\n  فکر کنم مال آ—\n"
    db.commit()
    asyncio.run(DramaProduction(tmp_path, DR.studio(), SoundStudio(tmp_path, FakeSounds())).voice_all(DR.script_of(version), {}))
    twin = [x for x in DR.lines_of(db, version) if x.text == "فکر کنم مال آ—"]
    assert len(twin) == 2
    review = DR.open_review(db, version)
    DR.edit_fields(db, review, twin[1].id, {"text": "فکر کنم مال یه—"})
    asyncio.run(S.send_block(db, review, twin[1].id))
    lines = DR.lines_of(db, version)
    assert lines[2].text == "فکر کنم مال آ—" and lines[-1].text == "فکر کنم مال یه—"


def test_the_mix_is_refused_until_the_owner_finishes_and_after_any_change_and_takes_the_takes_he_finished_with(drama):
    db, _, version, _, _, tmp_path = drama
    review = DR.open_review(db, version)
    with pytest.raises(ApprovalRequired, match="not approved in the review"):
        DR.approved_takes(db, version)
    review.status = "approved"
    DR.on_finish(db, review)
    db.commit()
    reviewed = DR.approved_takes(db, version)
    assert set(reviewed["attempts"]) == set(reviewed["takes"]) == {"L001", "L002", "L003", "L004", "L005"} and set(reviewed["attempts"].values()) == {0}
    S.activate(db, review, "L001", 1)
    with pytest.raises(ApprovalRequired):
        DR.approved_takes(db, version)
    production = DramaProduction(tmp_path, DR.studio(), SoundStudio(tmp_path, FakeSounds()))
    save_plan(plan_from_dict(SAMPLE_PLAN), tmp_path / "plan.json")
    stale = {"attempts": {}, "takes": {**reviewed["takes"], "L002": "other.mp3:0"}}
    with pytest.raises(ApprovalRequired, match="not the ones the owner reviewed"):
        asyncio.run(production.render(DR.script_of(version), Path(tmp_path / "out.mp3"), None, approved=True, plan_file=tmp_path / "plan.json", reviewed=stale))


def test_the_routes_open_play_correct_send_tick_finish_and_reopen_and_the_case_finds_its_drama(client, drama, monkeypatch):
    db, case, version, voices, paid, tmp_path = drama
    monkeypatch.setattr("app.core.files.allowed_roots", lambda: [tmp_path.resolve()])
    base = V.format(version.id)
    assert client.get(base).json() == {"exists": False, "kind": "drama", "version_id": version.id, "can_open": True}
    found = client.get(f"/api/cases/{case.id}/audio-drama").json()
    assert found == {"version_id": version.id, "language": "fa", "review_status": None}
    opened = client.post(f"{base}/open").json()
    assert opened["kind"] == "drama" and len(opened["blocks"]) == 5 and opened["blocks"][3]["role"] == "اپراتور" and opened["blocks"][2]["interrupted"] is True
    assert client.get(opened["blocks"][0]["takes"][0]["audio_url"]).status_code == 200
    assert client.put(f"{base}/blocks/L004/line", json={"text": "آروم باشید."}).json() == {"ok": True}
    edited = client.get(base).json()["blocks"][3]
    assert edited["needs_sending"] and edited["role"] == "اپراتور" and edited["sent_text"] == "آروم باشید."
    assert client.post(f"{base}/finish").status_code == 409, "a corrected line that is not voiced stops the finish"
    sent = client.post(f"{base}/blocks/L004/send").json()
    assert [(t["take_no"], t["active"]) for t in sent["takes"]] == [(1, False), (2, True)] and len(voices.requests) == paid + 1
    finished = client.post(f"{base}/finish").json()
    assert finished["approved"] is True and finished["status"] == "approved"
    assert client.post(f"{base}/blocks/L004/takes/1/activate").status_code == 200
    assert client.get(base).json()["status"] == "open", "any change reopens the review"
    assert client.post(f"{base}/finish").json()["approved"] is True and client.post(f"{base}/reopen").json()["approved"] is False
    assert json.loads(S.get_review(db, version, DR.DRAMA).assembled_takes_json)["attempts"]["L004"] == 0


def test_an_approval_holds_the_matching_it_was_made_with_and_a_changed_matching_voids_it(drama, monkeypatch):
    from app.audiodrama.matching import matching_hash

    db, _, version, _, _, _ = drama
    review = DR.open_review(db, version)
    review.status = "approved"
    DR.on_finish(db, review)
    db.commit()
    reviewed = DR.approved_takes(db, version)
    assert reviewed["matching"] == matching_hash(ai_config.audiodrama_settings())
    monkeypatch.setattr(ai_config.audiodrama_settings().matching.tone, "keep_character", 0.9)
    with pytest.raises(ApprovalRequired, match="matching changed"):
        DR.approved_takes(db, version)
