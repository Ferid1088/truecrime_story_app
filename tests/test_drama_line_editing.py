# ruff: noqa: F811  (the drama fixture is imported and used as an argument)
"""Everything of a drama line can be changed or taken away in the review: its words, tone, tag, role, voice and cut-off dash are written in the screenplay text of the version (so the script,
the review and the mix agree), a line can be deleted and put back until the owner approves, and a line can be added. Block ids and take files stay as they were; only a change of what the voice
is sent needs a new take."""

from __future__ import annotations

import asyncio
import json

import pytest
from test_drama_review import drama, test_pool  # noqa: F401  (the fixtures)

from app.audiodrama.edit import edit_line
from app.audiodrama.parser import ScriptError, ScriptParser
from app.audiodrama.production import ApprovalRequired
from app.core.ai_config import ai_config
from app.documentary.block_review import drama_review as DR
from app.documentary.block_review import service as S

TAGS = list(ai_config.audiodrama_settings().audio_tags.tags.values())
NAMES = {"JBFqnCBsd6RMkjVDRZzb": "George", "21m00Tcm4TlvDq8ikWAM": "Rachel", "pqHfZKP75CvOlQylNhV4": "Bill"}
CAST = "نمایش\nCast\nراوی  Bill pqHfZKP75CvOlQylNhV4 narrator\nزن  Rachel 21m00Tcm4TlvDq8ikWAM a\n=====\nScene 1 — x\n=====\n"


def parse(text):
    return ScriptParser().parse(text, "fa")


def test_a_header_can_carry_a_tag_a_voice_and_none_and_the_tone_alone_still_maps_to_a_tag():
    text = CAST + "زن  «ترسیده» [whispers] {George}\n  اول.\nزن  «بغض» [none]\n  دوم.\nزن  «بغض»\n  سوم.\nراوی\n  چهارم.\n" + "زن  «آرام»\n  پر.\n" * 12
    first, second, third, fourth = parse(text).lines()[:4]
    assert (first.tag, first.tag_mode, first.voice_id) == ("[whispers]", "set", "JBFqnCBsd6RMkjVDRZzb") and first.tone == "ترسیده"
    assert (second.tag, second.tag_mode) == ("", "none"), "the tone says crying but the header says no tag"
    assert (third.tag, third.tag_mode) == ("[crying]", "") and (fourth.tone, fourth.tag) == ("", "")


def test_a_tag_outside_the_whitelist_and_a_voice_outside_the_pool_are_refused():
    with pytest.raises(ScriptError, match="not in the whitelist"):
        parse(CAST + "زن  «x» [moaning]\n  اول.\n")
    with pytest.raises(ScriptError, match="voice pool"):
        parse(CAST + "زن  «x» {Nobody}\n  اول.\n")


def test_a_written_tag_counts_against_the_share_of_tagged_lines():
    many = "".join(f"زن  «بغض»\n  خط {n}.\n" for n in range(8))
    lines = parse(CAST + "زن  «x» [angry]\n  اول.\n" + many).lines()
    assert sum(1 for line in lines if line.tag) == int(ai_config.audiodrama_settings().audio_tags.max_share * len(lines)) and lines[0].tag == "[angry]"


EDIT = CAST + "راوی  «آرام»\n  اول.\n  ⏸ یک ثانیه\n  دوم.\nزن  «ترسیده» [whispers]\n  سلام.\n"


def rows_of(text, changes, line="L002"):
    return edit_line(text, parse(text), line, changes, NAMES).splitlines()


def test_clearing_the_tone_and_the_tag_is_written_in_the_text_and_read_back():
    changed = "\n".join(rows_of(EDIT, {"tone": "", "tag": ""}, "L003"))
    line = parse(changed).lines()[2]
    assert (line.tone, line.tag, line.tag_mode) == ("", "", "none") and "زن [none]" in changed


def test_role_voice_tag_words_and_the_cut_off_dash_are_changed_by_their_own_fields():
    text = "\n".join(rows_of(EDIT, {"role": "راوی", "voice": "George", "tag": "[angry]", "text": "سلام دنیا.", "interrupted": True}, "L003"))
    line = parse(text).lines()[2]
    assert (line.speaker, line.voice_id, line.tag, line.text, line.unfinished) == ("راوی", "JBFqnCBsd6RMkjVDRZzb", "[angry]", "سلام دنیا—", True)
    back = parse("\n".join(rows_of(text, {"interrupted": False, "voice": ""}, "L003"))).lines()[2]
    assert back.text == "سلام دنیا" and not back.unfinished and back.voice_id == ""


def test_a_header_changed_on_a_part_of_a_speech_belongs_to_that_part_only():
    lines = parse("\n".join(rows_of(EDIT, {"tone": "تند", "tag": "[angry]"}, "L002"))).lines()
    assert (lines[0].tone, lines[0].tag_mode) == ("آرام", "") and (lines[1].tone, lines[1].tag) == ("تند", "[angry]") and lines[2].speaker == "زن"
    first = parse("\n".join(rows_of(EDIT, {"tone": "تند"}, "L001"))).lines()
    assert (first[0].tone, first[1].tone) == ("تند", "آرام"), "the part after the pause keeps the tone it had"


def test_the_words_of_a_line_over_several_rows_are_replaced_in_the_first_row():
    text = CAST + "زن  «x»\n  اول.\n  دوم.\n"
    assert parse("\n".join(rows_of(text, {"text": "فقط یکی."}, "L001"))).lines()[0].text == "فقط یکی."


def test_a_tone_a_role_label_that_keeps_the_voice_and_the_pool_voice_of_the_role_do_not_need_a_new_take_but_a_tag_a_voice_and_words_do(drama):
    db, _, version, *_ = drama
    review = DR.open_review(db, version)
    block = S.block_of(db, review, "L004")
    assert not S.needs_sending(db, block)
    DR.edit_fields(db, review, "L004", {"tone": "کاملاً دیگه"})
    assert not S.needs_sending(db, block) and block.edited
    DR.edit_fields(db, review, "L004", {"tag": "[whispers]"})
    assert S.needs_sending(db, block)
    DR.edit_fields(db, review, "L004", {"tag": ""})
    assert not S.needs_sending(db, block), "no tag is what the take was made from"
    DR.edit_fields(db, review, "L004", {"voice": "George"})
    assert S.needs_sending(db, block)
    DR.edit_fields(db, review, "L004", {"voice": ""})
    DR.edit_fields(db, review, "L004", {"text": "یه چیز دیگه."})
    assert S.needs_sending(db, block)


def test_what_the_voice_is_sent_is_shown_next_to_the_words_and_clearing_the_tag_removes_it_from_the_voice_text(drama):
    db, _, version, *_ = drama
    review = DR.open_review(db, version)
    DR.edit_fields(db, review, "L003", {"tag": "[whispers]"})
    assert DR.extras_for(db, version)["L003"]["sent_text"].startswith("[whispers] ")
    DR.edit_fields(db, review, "L003", {"tag": ""})
    extra = DR.extras_for(db, version)["L003"]
    assert extra["sent_text"] == "فکر کنم مال آ—" and extra["tag"] == "" and extra["tag_mode"] == "none"


def test_a_changed_line_is_voiced_with_its_tag_and_voice_and_the_tag_is_no_word_of_the_take(drama):
    db, _, version, voices, paid, _ = drama
    review = DR.open_review(db, version)
    DR.edit_fields(db, review, "L004", {"tag": "[angry]", "voice": "George"})
    row = asyncio.run(S.send_block(db, review, "L004"))
    assert len(voices.requests) == paid + 1 and voices.requests[-1].text.startswith("[angry] ") and voices.requests[-1].voice_id == "JBFqnCBsd6RMkjVDRZzb" and row.take_no == 2
    assert not S.needs_sending(db, S.block_of(db, review, "L004"))
    S.activate(db, review, "L004", 1)                         # the first take: no tag, the role's own voice
    line = DR.lines_of(db, version)[3]
    assert (line.tag, line.voice_id) == ("", "") and not S.needs_sending(db, S.block_of(db, review, "L004"))


def test_a_deleted_line_leaves_the_script_keeps_its_block_and_can_be_put_back_where_it_was(drama):
    db, _, version, *_ = drama
    review = DR.open_review(db, version)
    before = [line.text for line in DR.lines_of(db, version)]
    DR.delete_block(db, review, "L003")
    assert [line.text for line in DR.lines_of(db, version)] == before[:2] + before[3:]
    assert [b.block_id for b in S.blocks_of(db, review)] == ["L001", "L002", "L004", "L005"]
    extras = DR.extras_for(db, version)
    assert extras["L004"]["role"] == "اپراتور" and extras["L005"]["role"] == "راوی", "block ids stay with their lines after a deletion"
    assert DR.overview_extras(db, version, review)["deleted"][0]["block_id"] == "L003" and not S.needs_sending(db, S.block_of(db, review, "L004"))
    DR.restore_block(db, review, "L003")
    assert [line.text for line in DR.lines_of(db, version)] == before and [b.block_id for b in S.blocks_of(db, review)] == ["L001", "L002", "L003", "L004", "L005"]
    assert DR.extras_for(db, version)["L003"]["role"] == "مرد سگ‌گردان" and not S.needs_sending(db, S.block_of(db, review, "L003"))


def test_a_line_added_after_a_line_is_a_block_without_a_take_in_the_right_place_and_stops_the_finish_until_it_is_voiced(drama, client, monkeypatch, tmp_path):
    db, _, version, voices, paid, _ = drama
    review = DR.open_review(db, version)
    block = DR.add_block_after(db, review, "L004", {"role": "اپراتور", "text": "صبر کنید.", "tone": "آروم", "tag": "[slowly]", "voice": "George"})
    assert block.block_id == "N001" and [b.block_id for b in S.blocks_of(db, review)] == ["L001", "L002", "L003", "L004", "N001", "L005"]
    lines = DR.lines_of(db, version)
    assert lines[4].text == "صبر کنید." and lines[4].tag == "[slowly]" and lines[4].voice_id == "JBFqnCBsd6RMkjVDRZzb" and lines[5].speaker == "راوی"
    assert S.needs_sending(db, block) and not S.takes_of(db, block)
    row = asyncio.run(S.send_block(db, review, "N001"))
    assert row.take_no == 1 and row.active and len(voices.requests) == paid + 1 and not S.needs_sending(db, block)


def test_a_line_added_after_the_first_part_of_a_speech_goes_after_the_whole_speech(drama):
    db, _, version, *_ = drama
    review = DR.open_review(db, version)
    DR.add_block_after(db, review, "L001", {"role": "اپراتور", "text": "وسط."})
    texts = [line.text for line in DR.lines_of(db, version)]
    assert texts.index("وسط.") == 2 and [b.block_id for b in S.blocks_of(db, review)][:4] == ["L001", "L002", "N001", "L003"]


def test_the_approval_after_deleting_and_adding_is_keyed_by_the_ids_the_mix_reads_and_any_change_voids_it(drama):
    db, _, version, voices, paid, tmp = drama
    review = DR.open_review(db, version)
    DR.delete_block(db, review, "L003")
    DR.add_block_after(db, review, "L004", {"role": "اپراتور", "text": "یه خط تازه."})
    asyncio.run(S.send_block(db, review, "N001"))
    review.status = "approved"
    DR.on_finish(db, review)
    db.commit()
    approved = DR.approved_takes(db, version)
    assert list(approved["attempts"]) == ["L001", "L002", "L003", "L004", "L005"] and set(approved["takes"]) == set(approved["attempts"])
    assert len(voices.requests) == paid + 1, "nothing of the untouched lines was voiced again"
    DR.edit_fields(db, review, "L001", {"tone": "x"})
    with pytest.raises(ApprovalRequired):
        DR.approved_takes(db, version)


def test_bad_changes_are_refused_and_the_last_line_stays(drama):
    db, _, version, *_ = drama
    review = DR.open_review(db, version)
    for fields, message in [({"role": "ناشناس"}, "no role"), ({"tag": "[moaning]"}, "whitelist"), ({"voice": "Nobody"}, "voice pool"), ({"text": "  "}, "needs words")]:
        with pytest.raises(S.ReviewError, match=message):
            DR.edit_fields(db, review, "L004", fields)
    for block_id in ("L001", "L002", "L003", "L004"):
        DR.delete_block(db, review, block_id)
    with pytest.raises(S.ReviewError, match="last line"):
        DR.delete_block(db, review, "L005")


def test_the_routes_change_delete_restore_and_add_lines_and_the_overview_offers_the_options(client, drama, monkeypatch):
    db, _, version, voices, paid, tmp_path = drama
    monkeypatch.setattr("app.core.files.allowed_roots", lambda: [tmp_path.resolve()])
    base = f"/api/documentary/versions/{version.id}/drama-voice-review"
    client.post(f"{base}/open")
    assert client.put(f"{base}/blocks/L003/line", json={"tone": "", "tag": "", "voice": "George", "interrupted": False}).json() == {"ok": True}
    review = client.get(base).json()
    line = next(b for b in review["blocks"] if b["block_id"] == "L003")
    assert (line["tone"], line["tag"], line["voice_written"], line["interrupted"], line["needs_sending"]) == ("", "", "George", False, True)
    assert set(review["options"]["tags"]) == set(TAGS) and "اپراتور" in review["options"]["roles"] and {"George", "Bill"} <= {v["name"] for v in review["options"]["voices"]}
    assert client.put(f"{base}/blocks/L003/line", json={"role": "ناشناس"}).status_code == 409
    assert client.delete(f"{base}/blocks/L002").json() == {"ok": True}
    review = client.get(base).json()
    assert [b["block_id"] for b in review["blocks"]] == ["L001", "L003", "L004", "L005"] and review["deleted"][0]["block_id"] == "L002"
    assert client.post(f"{base}/blocks/L002/restore").json() == {"ok": True}
    assert [b["block_id"] for b in client.get(base).json()["blocks"]] == ["L001", "L002", "L003", "L004", "L005"]
    added = client.post(f"{base}/blocks/L005/after", json={"role": "زن" if False else "راوی", "text": "پایان.", "tag": "[slowly]"}).json()
    assert added["block_id"] == "N001" and client.get(base).json()["blocks"][-1]["needs_sending"] is True
    assert client.post(f"{base}/finish").status_code == 409, "a line that has no take yet stops the finish"
    assert len(voices.requests) == paid, "nothing was voiced by editing"
    assert json.loads(client.get(base).text)["status"] == "open"


def test_the_perspective_and_the_performance_markers_survive_the_other_edits():
    text = "\n".join(rows_of(EDIT, {"perspective": "door", "text": "<unsure>ام... سلام. <sure speed=1.2>بیا."}, "L003"))
    line = parse(text).lines()[2]
    assert line.perspective == "door" and line.marked == "<unsure>ام... سلام. <sure speed=1.2>بیا." and line.text == "ام... سلام. بیا."
    after = parse("\n".join(rows_of(text, {"tone": "تند", "interrupted": True}, "L003"))).lines()[2]
    assert after.perspective == "door" and after.segments[1].speed == 1.2 and after.unfinished
    assert parse("\n".join(rows_of(text, {"perspective": ""}, "L003"))).lines()[2].perspective == ""
