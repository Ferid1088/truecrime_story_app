"""The hand review of a voiced narration: open it from the narration, correct a block (yellow, its words red), voice it again with the finglish as an alias,
tick takes, assemble from the ticked takes, approve. The voice is a fake: nothing is paid."""

from __future__ import annotations

import asyncio
import json
from uuid import uuid4

import pytest
from test_voice_render import FakeTTS, _block

from app.core.ai_config import ai_config
from app.db.models import (
    Case,
    StoryVersion,
    VoiceBlock,
    VoiceBlockTake,
    VoiceBlockWord,
    VoiceReview,
)
from app.documentary.block_review import edits as E
from app.documentary.block_review import service as S
from app.documentary.voice_render import VoiceRenderer

TEXTS = ["او آمد و نشست.", "دورِ تخت نبود.", "بعد رفت."]


class Voice(FakeTTS):
    """A fake voice that also makes pronunciation dictionaries."""

    def __init__(self):
        super().__init__()
        self.dictionaries: list[dict] = []

    async def create_pronunciation_dictionary(self, name: str, rules: list[dict]) -> dict:
        self.dictionaries.append({"name": name, "rules": rules})
        return {"id": f"dict{len(self.dictionaries)}", "version_id": f"v{len(self.dictionaries)}"}


@pytest.fixture
def narration(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(ai_config.voice, "work_dir", str(tmp_path))
    case = Case(canonical_title="Scratch: block review", slug=f"scratch-br-{uuid4().hex[:8]}", status="new", language="fa", origin="scratch")
    db_session.add(case)
    db_session.flush()
    version = StoryVersion(case_id=case.id, version=1, kind="spoken", language="fa", story_text=" ".join(TEXTS), narrative_angle="a", status="ready")
    db_session.add(version)
    db_session.commit()
    plan = {"language": "fa", "blocks": [{**_block(f"FA_B0{i}_g01_01", f"B0{i}", t), "pause_after_ms": 300, "pause_after_kind": "paragraph"} for i, t in enumerate(TEXTS, 1)]}
    monkeypatch.setattr(S, "performance_for_version", lambda db, v: plan)
    monkeypatch.setattr(ai_config.voice, "review_languages", ["fa"])
    voice = Voice()
    asyncio.run(VoiceRenderer(provider=voice, use_asr=False).render(plan, case_id=case.id, story_version_id=version.id))
    yield db_session, case, version, voice
    review = S.get_review(db_session, version)
    if review is not None:
        for block in db_session.query(VoiceBlock).filter_by(review_id=review.id).all():          # the removed ones too
            db_session.query(VoiceBlockTake).filter_by(block_pk=block.id).delete()
            db_session.query(VoiceBlockWord).filter_by(block_pk=block.id).delete()
        db_session.query(VoiceBlock).filter_by(review_id=review.id).delete()
        db_session.query(VoiceReview).filter_by(id=review.id).delete()
    db_session.query(StoryVersion).filter_by(case_id=case.id).delete()
    db_session.query(Case).filter_by(id=case.id).delete()
    db_session.commit()


def test_opening_registers_every_block_and_its_take_without_paying_and_once(narration):
    db, case, version, voice = narration
    before = len(voice.requests)
    review = S.open_review(db, version)
    assert [b.block_id for b in S.blocks_of(db, review)] == ["FA_B01_g01_01", "FA_B02_g01_01", "FA_B03_g01_01"]
    assert all(S.active_take(db, b).source == "original" and S.active_take(db, b).take_no == 1 for b in S.blocks_of(db, review))
    assert S.open_review(db, version).id == review.id and len(voice.requests) == before
    assert S.blocks_of(db, review)[1].voice_text == TEXTS[1] and not any(b.edited for b in S.blocks_of(db, review))


def test_a_correction_turns_the_block_yellow_and_its_words_red_for_good_and_waits_as_a_draft(narration):
    db, _, version, voice = narration
    review = S.open_review(db, version)
    sent = len(voice.requests)
    block = S.save_edit(db, review, "FA_B02_g01_01", None, [E.WordEdit(0, "دُورِ", "dore")])
    assert block.edited and block.draft_text == "دُورِ تخت نبود." and block.voice_text == TEXTS[1]
    words = S.words_of(db, block)
    assert (words[0].was, words[0].surface, words[0].finglish, words[0].pending) == ("دورِ", "دُورِ", "dore", True)
    assert S.needs_sending(db, block) and len(voice.requests) == sent, "nothing is voiced by a correction alone"


def test_sending_a_block_voices_it_with_the_finglish_as_an_alias_keeps_the_old_take_ticked_off_and_marks_stay(narration):
    db, _, version, voice = narration
    review = S.open_review(db, version)
    S.save_edit(db, review, "FA_B02_g01_01", None, [E.WordEdit(0, "دُورِ", "dore")])
    take = asyncio.run(S.send_block(db, review, "FA_B02_g01_01", provider=voice))
    block = S.block_of(db, review, "FA_B02_g01_01")
    assert voice.dictionaries == [{"name": f"review-{version.id}-FA_B02_g01_01-t2", "rules": [{"string_to_replace": "دُورِ", "type": "alias", "alias": "dore"}]}]
    sent = voice.requests[-1]
    assert sent.text == "دُورِ تخت نبود." and sent.pronunciation_dictionaries == [{"pronunciation_dictionary_id": "dict1", "version_id": "v1"}]
    assert sent.seed == json.loads(S.takes_of(db, block)[0].request_json)["seed"] + 1 and sent.settings == json.loads(S.takes_of(db, block)[0].request_json)["settings"]
    assert [(t.take_no, t.active, t.source) for t in S.takes_of(db, block)] == [(1, False, "original"), (2, True, "correction")] and take.take_no == 2
    assert block.voice_text == "دُورِ تخت نبود." and block.draft_text is None and block.edited
    assert S.words_of(db, block)[0].pending is False and S.words_of(db, block)[0].surface == "دُورِ", "the word stays red"
    assert not S.needs_sending(db, block)
    with pytest.raises(S.ReviewError, match="no correction to send"):
        asyncio.run(S.send_block(db, review, "FA_B02_g01_01", provider=voice))


def test_a_person_ticks_any_take_and_the_assembly_uses_what_is_ticked_without_paying(narration):
    db, _, version, voice = narration
    review = S.open_review(db, version)
    S.save_edit(db, review, "FA_B02_g01_01", "دورِ تخت نبود، نه.", [])
    asyncio.run(S.send_block(db, review, "FA_B02_g01_01", provider=voice))
    paid = len(voice.requests)
    first = asyncio.run(S.assemble(db, review))
    assert S.active_takes(db, review) == {"FA_B01_g01_01": 1, "FA_B02_g01_01": 2, "FA_B03_g01_01": 1} and first["blocks"] == 3
    assert (S.reviewed_folder(version) / "narration.mp3").exists() and len(voice.requests) == paid, "assembling pays nothing"
    S.activate(db, review, "FA_B02_g01_01", 1)
    assert not S.assembled_is_current(db, review) and S.block_of(db, review, "FA_B02_g01_01").voice_text == TEXTS[1]
    again = asyncio.run(S.assemble(db, review))
    assert again["duration_seconds"] < first["duration_seconds"] and S.assembled_is_current(db, review) and len(voice.requests) == paid
    S.activate(db, review, "FA_B02_g01_01", 2)
    assert S.active_take(db, S.block_of(db, review, "FA_B02_g01_01")).take_no == 2, "the person may tick again and again"
    with pytest.raises(S.ReviewError, match="no take 9"):
        S.activate(db, review, "FA_B02_g01_01", 9)


def test_approving_is_the_one_way_it_assembles_by_itself_makes_the_result_the_films_and_keeps_the_old_one(narration):
    db, _, version, voice = narration
    review = S.open_review(db, version)
    S.save_edit(db, review, "FA_B03_g01_01", "بعد رفت و آمد.", [])
    with pytest.raises(S.ReviewError, match="1 corrected block.*not voiced yet.*send them first"):
        asyncio.run(S.approve(db, review))                       # a correction that was not voiced would be missing
    asyncio.run(S.send_block(db, review, "FA_B03_g01_01", provider=voice))
    paid = len(voice.requests)
    main = S.narration_folder(version)
    old_sha = S.sha256_of(main / "narration.mp3")
    assert review.status == "open" and not S.assembled_is_current(db, review), "nothing was assembled by hand"
    state = asyncio.run(S.approve(db, review))                   # one call: assemble, make it the film's, approve
    assert review.status == "approved" and state["approved"] is True and S.assembled_is_current(db, review) and len(voice.requests) == paid, "nothing is paid"
    assert state["narration_sha256"] == S.sha256_of(main / "narration.mp3") != old_sha
    kept = list(main.glob("before_review_*/narration.mp3"))
    assert len(kept) == 1 and S.sha256_of(kept[0]) == old_sha
    manifest = json.loads((main / "manifest.json").read_text(encoding="utf-8"))
    assert "/reviewed/" not in json.dumps(manifest["files"]) and manifest["joins"]["checked"] == 2, "the joins of the narration were checked"


def test_an_assembly_made_by_hand_is_used_when_it_is_current_and_made_again_when_the_ticks_changed(narration):
    db, _, version, voice = narration
    review = S.open_review(db, version)
    first = asyncio.run(S.assemble(db, review))
    stamp = review.assembled_at
    asyncio.run(S.approve(db, review))
    assert review.assembled_at == stamp, "a current assembly is not made again"
    asyncio.run(S.send_block(db, review, "FA_B02_g01_01", provider=voice, again=True))
    assert not S.assembled_is_current(db, review)
    asyncio.run(S.approve(db, review))                            # the ticks changed: assembled again, approved again
    assert review.assembled_at > stamp and S.assembled_is_current(db, review) and first["blocks"] == 3


def test_any_block_can_be_voiced_again_as_often_as_wanted_with_a_new_seed_and_every_take_stays(narration):
    db, _, version, voice = narration
    review = S.open_review(db, version)
    with pytest.raises(S.ReviewError, match="no correction to send"):
        asyncio.run(S.send_block(db, review, "FA_B03_g01_01", provider=voice))
    seeds = []
    for turn in (2, 3, 4):
        take = asyncio.run(S.send_block(db, review, "FA_B03_g01_01", provider=voice, again=True))
        seeds.append(voice.requests[-1].seed)
        assert take.take_no == turn and take.source == "correction" and voice.requests[-1].text == TEXTS[2] and voice.dictionaries == []
    block = S.block_of(db, review, "FA_B03_g01_01")
    original_seed = json.loads(S.takes_of(db, block)[0].request_json)["seed"]
    assert seeds == [original_seed + 1, original_seed + 2, original_seed + 3], "every voicing is another take, never the old one again"
    assert [(t.take_no, t.active) for t in S.takes_of(db, block)] == [(1, False), (2, False), (3, False), (4, True)]
    assert not block.edited and block.voice_text == TEXTS[2], "a new take of the same words is not a correction: the block stays unmarked"
    S.save_edit(db, review, "FA_B03_g01_01", "بعد رفت و آمد.", [])        # then corrected, and voiced again
    last = asyncio.run(S.send_block(db, review, "FA_B03_g01_01", provider=voice, again=True))
    assert last.take_no == 5 and voice.requests[-1].text == "بعد رفت و آمد." and S.block_of(db, review, "FA_B03_g01_01").edited


def test_replace_in_all_blocks_previews_first_then_corrects_every_block_that_has_the_words(narration):
    db, _, version, voice = narration
    review = S.open_review(db, version)
    S.block_of(db, review, "FA_B03_g01_01").voice_text = "بعد نُه یک یک رفت."          # the words stand in the block as it was voiced, like «تماس نُه یک یک» in the narration
    db.commit()
    texts = {b.block_id: b.voice_text for b in S.blocks_of(db, review)}
    with pytest.raises(S.ReviewError, match="give the words"):
        S.replace_everywhere(db, review, "نُه یک یک", "نُه یک یک", True)
    seen = S.replace_everywhere(db, review, "نُه یک یک", "نهصد و یازده", apply=False)
    assert [(m["block_id"], m["count"]) for m in seen] == [("FA_B03_g01_01", 1)] and seen[0]["after"].count("نهصد و یازده") == 1
    assert S.block_of(db, review, "FA_B03_g01_01").draft_text is None and not S.block_of(db, review, "FA_B01_g01_01").edited, "a preview changes nothing"
    done = S.replace_everywhere(db, review, "نه یک یک", "نهصد و یازده", apply=True)
    block = S.block_of(db, review, "FA_B03_g01_01")
    assert len(done) == 1 and block.draft_text == "بعد نهصد و یازده رفت." and block.edited and S.needs_sending(db, block)
    assert [w.surface for w in S.words_of(db, block).values()] == ["نهصد", "و", "یازده"] and {w.was for w in S.words_of(db, block).values()} == {"نُه", "یک"}
    assert {b.block_id: b.voice_text for b in S.blocks_of(db, review)} == texts and not S.block_of(db, review, "FA_B02_g01_01").edited
    sent = asyncio.run(S.send_block(db, review, "FA_B03_g01_01", provider=voice))
    assert voice.requests[-1].text == "بعد نهصد و یازده رفت." and sent.active


def test_a_block_voiced_again_gets_the_same_settings_and_the_same_post_speed_as_every_other_block(narration, monkeypatch):
    """The take the review makes must sound like the rest of the narration: the voice settings of the original take (speed 1.2, stability 0.2 for Persian)
    and the language's post speed (1.055) when the finished file is made."""
    from app.documentary import voice_render as VR

    tempos: list[float] = []
    original = VR.A.to_wav
    monkeypatch.setattr(VR.A, "to_wav", lambda *a, **k: (tempos.append(a[5]), original(*a, **k))[1])      # (raw, wav, rate, start, end, tempo)
    db, _, version, voice = narration
    review = S.open_review(db, version)
    S.save_edit(db, review, "FA_B02_g01_01", "دورِ تخت نبود، نه.", [])
    tempos.clear()
    asyncio.run(S.send_block(db, review, "FA_B02_g01_01", provider=voice))
    old, new = S.takes_of(db, S.block_of(db, review, "FA_B02_g01_01"))
    assert json.loads(new.request_json)["settings"] == json.loads(old.request_json)["settings"], "the same voice settings as the original take"
    sent = voice.requests[-1]
    assert (sent.model_id, sent.settings["speed"], sent.settings["stability"]) == ("eleven_v4", 1.2, 0.2), "what ElevenLabs gets: speed 1.2, stability 0.2"
    assert tempos == [ai_config.voice.post_speed["fa"]] == [1.055], "the finished block is the raw take played 1.055 times faster, like every other block"


def test_a_block_is_voiced_only_with_the_required_speed_stability_and_post_speed_and_nothing_is_paid_otherwise(narration, monkeypatch):
    db, _, version, voice = narration
    review = S.open_review(db, version)
    want = ai_config.voice.review_required["fa"]
    assert (want.speed, want.stability, want.post_speed) == (1.2, 0.2, 1.055), "the owner's values, in the config"
    sent = len(voice.requests)
    # 1. the take it copies the settings from has another speed: refused before anything is voiced
    first = S.takes_of(db, S.block_of(db, review, "FA_B01_g01_01"))[0]
    record = json.loads(first.request_json)
    first.request_json = json.dumps({**record, "settings": {**record["settings"], "speed": 1.0}})
    db.commit()
    with pytest.raises(S.ReviewError, match="speed 1.0 instead of 1.2"):
        asyncio.run(S.send_block(db, review, "FA_B01_g01_01", provider=voice, again=True))
    first.request_json = json.dumps({**record, "settings": {**record["settings"], "stability": 0.5}})
    db.commit()
    with pytest.raises(S.ReviewError, match="stability 0.5 instead of 0.2"):
        asyncio.run(S.send_block(db, review, "FA_B01_g01_01", provider=voice, again=True))
    first.request_json = json.dumps(record)
    db.commit()
    # 2. the film's post speed is not the required one
    monkeypatch.setattr(ai_config.voice, "post_speed", {"fa": 1.0})
    with pytest.raises(S.ReviewError, match="post_speed 1.0 instead of 1.055"):
        asyncio.run(S.send_block(db, review, "FA_B01_g01_01", provider=voice, again=True))
    assert len(voice.requests) == sent and voice.dictionaries == [], "nothing was sent to the voice, nothing was paid"
    assert [t.take_no for t in S.takes_of(db, S.block_of(db, review, "FA_B01_g01_01"))] == [1]
    # 3. with the required values it is voiced, and the take says what it was voiced with
    monkeypatch.setattr(ai_config.voice, "post_speed", {"fa": 1.055})
    take = asyncio.run(S.send_block(db, review, "FA_B01_g01_01", provider=voice, again=True))
    assert take.take_no == 2 and (voice.requests[-1].settings["speed"], voice.requests[-1].settings["stability"]) == (1.2, 0.2)


def test_a_changed_pause_or_cut_in_the_config_makes_the_assembled_narration_out_of_date_and_approving_assembles_again(narration, monkeypatch):
    db, _, version, voice = narration
    review = S.open_review(db, version)
    asyncio.run(S.assemble(db, review))
    stamp = review.assembled_at
    assert S.assembled_is_current(db, review)
    joins = ai_config.voice.joins["fa"]
    monkeypatch.setattr(joins, "silence_ms", {**joins.silence_ms, "paragraph": joins.silence_ms["paragraph"] + 100})          # the blocks of this narration are different beats
    assert not S.assembled_is_current(db, review), "the silence of the joins changed: the assembled narration is of the old one"
    asyncio.run(S.approve(db, review))
    assert review.assembled_at > stamp and S.assembled_is_current(db, review), "approving made it again with the new silence"
    new_gap = [b["pause_after_ms"] for b in json.loads((S.narration_folder(version) / "manifest.json").read_text(encoding="utf-8"))["timeline"]["blocks"]][0]
    edge = ai_config.voice.edges["fa"]
    assert new_gap == joins.silence_ms["paragraph"] - edge.tail_keep_ms - edge.lead_keep_ms == 630
    monkeypatch.setattr(ai_config.voice.edges["fa"], "fade_out_ms", 45)
    assert not S.assembled_is_current(db, review), "the cut changed too"


def test_a_removed_block_is_gone_from_the_review_and_from_the_approved_narration_and_the_last_block_stays(narration):
    db, _, version, _ = narration
    review = S.open_review(db, version)
    S.remove_block(db, review, "FA_B02_g01_01")
    assert [b.block_id for b in S.blocks_of(db, review)] == ["FA_B01_g01_01", "FA_B03_g01_01"]
    with pytest.raises(S.ReviewError, match="no block"):
        S.save_edit(db, review, "FA_B02_g01_01", "x", [])
    with pytest.raises(S.ReviewError, match="no block"):
        S.remove_block(db, review, "FA_B02_g01_01")
    asyncio.run(S.assemble(db, review))
    manifest = json.loads((S.reviewed_folder(version) / "manifest.json").read_text(encoding="utf-8"))
    assert [b["block_id"] for b in manifest["blocks"]] == ["FA_B01_g01_01", "FA_B03_g01_01"], "the narration is assembled without the removed block"
    S.remove_block(db, review, "FA_B01_g01_01")
    with pytest.raises(S.ReviewError, match="last block"):
        S.remove_block(db, review, "FA_B03_g01_01")


def test_approving_mixes_the_music_under_the_reviewed_narration_at_once(narration, monkeypatch):
    """The owner's review replaced the narration of the Frankfurt film after the voice stage was done: the film had no music at all (its manifest lost the mix). The approval mixes the music itself."""
    db, _, version, voice = narration
    review = S.open_review(db, version)
    S.save_edit(db, review, "FA_B03_g01_01", "بعد رفت و آمد.", [])
    asyncio.run(S.send_block(db, review, "FA_B03_g01_01", provider=voice))
    mixed = []

    async def mix(manifest, plan, out, **kw):
        mixed.append((manifest["language"], out))
        return manifest

    monkeypatch.setattr(S, "mix_narration", mix)
    asyncio.run(S.approve(db, review))
    assert mixed == [("fa", S.narration_folder(version))]
