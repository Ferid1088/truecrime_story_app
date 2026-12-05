"""Owner decision 2026-12-05: spoken Persian must read like a native speaker wrote it (not like English calques). The owner's corrections are data the writers and the
native editor read; a strong model that is not the writer edits each beat; its rewrite is taken only when it is safe; the audio drama's lines go through it too."""

import asyncio
import json

import pytest
from audiodrama_support import FIXTURE, FakeGen
from test_spoken_audio import SpokenGen, _narrate

from app.agents.spoken_review import SpokenReviewer
from app.audiodrama.agents import DramaWriter
from app.audiodrama.parser import ScriptParser
from app.core.ai_config import ai_config
from app.documentary import native as N
from app.documentary.spoken import writer_system_prompt
from app.providers.generation.base import GenerationResult


@pytest.fixture
def corrections(monkeypatch):
    """The running config's corrections, restored after a test that adds one."""
    monkeypatch.setattr(ai_config, "native_corrections", {k: list(v) for k, v in ai_config.native_corrections.items()})


def test_the_owners_persian_corrections_are_data_and_every_kind_is_a_known_kind():
    rows = ai_config.native_corrections["fa"]
    kinds = set(ai_config.native_writer_settings().kinds)
    assert {r.kind for r in rows} <= kinds and len(rows) >= 9
    assert {"wrong_word_sense", "calque", "literal_metaphor", "vague_question", "meaningless_sentence", "report_word"} <= {r.kind for r in rows}
    assert any("می‌گرده" in r.wrong and "قدم" in r.right for r in rows)


def test_the_corrections_reach_the_persian_writer_and_the_editor_but_not_a_language_without_any():
    assert "NATIVE CORRECTIONS" in writer_system_prompt("fa") and "قدم می‌زنه" in writer_system_prompt("fa")
    assert "NATIVE CORRECTIONS" in N.reviewer_system_prompt("fa") and "(cut the sentence)" in N.corrections_block("fa")
    assert "NATIVE CORRECTIONS" not in writer_system_prompt("de") and N.corrections_block("de") == ""


def test_every_writer_is_told_to_write_natively_not_to_translate():
    for language in ("fa", "de", "en"):
        assert "WRITE IT NATIVELY" in writer_system_prompt(language)
    assert "ترجمه‌ی کلمه‌به‌کلمه" in writer_system_prompt("fa")


def test_one_reviewer_does_every_check_on_a_model_that_is_not_the_writers():
    assert ai_config.model_for("spoken_reviewer") != ai_config.model_for("spoken_writer")
    assert any("spoken_reviewer" in g.reviewers for g in ai_config.review_independence.all_groups())
    for old in ("spoken_meaning_checker", "spoken_style_critic", "spoken_addition_inspector", "spoken_grammar_fixer", "spoken_native_reviewer", "spoken_back_translator"):
        assert old not in ai_config.agents and old not in ai_config.generation_provider().routing
    assert ai_config.agents["spoken_reviewer"].role == "spoken_reviewer" and ai_config.agents["spoken_reviewer"].output == "json"


def test_the_reviewers_prompt_holds_every_check_in_its_own_field():
    text = N.reviewer_system_prompt("fa")
    for field in ('"facts"', '"back_translation"', '"verdict"', '"problems"', '"corrected"', "missing", "added", "changed", "certainty"):
        assert field in text
    assert all(kind in text for kind in ai_config.native_writer_settings().kinds) and "کرد" in text
    assert "SOURCE BEATS (JSON; the same in every round)" not in N.reviewer_prefix("fa", None) and "SOURCE BEATS (JSON; the same in every round)" in N.reviewer_prefix("fa", {"B01": "text"})


def test_a_correction_is_added_to_the_file_and_the_running_config_and_replaces_an_older_one_of_the_same_words(tmp_path, corrections):
    target = tmp_path / "native_corrections.json"
    target.write_text(json.dumps({"native_corrections": {"fa": []}}), encoding="utf-8")
    N.add_correction("fa", "«غلط»", "«درست»", "calque", "because", path=target)
    N.add_correction("fa", "«غلط»", "«درست‌تر»", "calque", "better", path=target)
    saved = json.loads(target.read_text(encoding="utf-8"))["native_corrections"]["fa"]
    assert [r["right"] for r in saved] == ["«درست‌تر»"]
    assert [r.right for r in ai_config.native_corrections["fa"] if r.wrong == "«غلط»"] == ["«درست‌تر»"]
    assert "«درست‌تر»" in N.corrections_block("fa")
    with pytest.raises(ValueError, match="unknown kind"):
        N.add_correction("fa", "x", "y", "no_such_kind", "w", path=target)
    with pytest.raises(ValueError, match="unknown language"):
        N.add_correction("xx", "x", "y", "calque", "w", path=target)


def test_the_cli_writes_a_correction_with_the_same_service():
    import scripts.native_correction_add as cli
    assert cli.add_correction is N.add_correction


def test_a_short_line_may_change_a_few_words_a_long_beat_only_its_share_and_a_big_fix_more():
    assert SpokenReviewer.correction_problem("چقدر؟", "چی می‌بینی اون زیر؟", "fa", False) is None
    long = " ".join(f"کلمه{i}" for i in range(40))
    rewritten = long.replace("کلمه1 ", "الف ب ج د ه و ز ", 1).replace("کلمه2 ", "ح ط ی ک ل م ن ", 1).replace("کلمه3 ", "س ع ف ص ق ر ", 1)
    assert "changed" in SpokenReviewer.correction_problem(long, rewritten, "fa", False)
    assert SpokenReviewer.correction_problem(long, rewritten, "fa", True) is None


def test_a_digit_the_beat_did_not_have_is_refused_but_a_digit_written_out_in_words_is_a_fix():
    before = "ساعت 9 صبح بود و یه استخون زیر ورق پیدا شد و بعد همه اومدن."
    assert SpokenReviewer.correction_problem(before, before.replace("9", "نه"), "fa", False) is None
    assert SpokenReviewer.correction_problem(before, before.replace("9", "10"), "fa", False) == "touched a digit"
    assert SpokenReviewer.correction_problem(before, "", "fa", False) == "empty"


class Calls:
    """The reviewer's model call as a test sees it: the one JSON agent, with what it answers per beat."""

    def __init__(self, rewrite=lambda t: None, facts=None, verdict="storyteller"):
        self.rewrite, self.facts, self.verdict, self.seen = rewrite, facts or {}, verdict, []

    async def __call__(self, db, case_id, label, role, system, payload, prefix=None, cache_key=None):
        self.seen.append((role, system, payload, prefix, cache_key))
        beats = [{"beat_id": b["beat_id"], "verdict": self.verdict, "back_translation": "the literal english",
                  "facts": self.facts.get(b["beat_id"], {}), "problems": [{"type": "calque", "quote": "q", "why": "w", "extra": "ignored"}],
                  "corrected": self.rewrite(b["text"])} for b in payload["beats"]]
        return {"beats": beats}, GenerationResult(text="{}", model=f"m/{role}", provider="fake")


BEATS = [{"id": "B01", "text": "یکی‌شون داره با سگش می‌گرده و چیزی بو می‌کنه توی پارک. " * 3 + "ساعت نُه صبحه."}, {"id": "B02", "text": "یه جمله‌ی دیگه."}]


def review(calls, mode="review", beats=BEATS, source=None):
    return asyncio.run(SpokenReviewer(calls).review(None, 7, "fa", beats, source, mode))


def test_one_call_answers_every_check_for_all_beats_in_separate_fields_with_a_stable_prefix_first():
    calls = Calls(lambda t: t.replace("می‌گرده", "قدم می‌زنه", 1) if "می‌گرده" in t else None, facts={"B02": {"added": ["a court"]}})
    rows, n = review(calls, source={"B01": "One walks his dog.", "B02": "Another."})
    assert n == 1 and len(calls.seen) == 1
    role, system, payload, prefix, key = calls.seen[0]
    assert role == "spoken_reviewer" and system.startswith("TASK:") and payload["mode"] == "review" and [b["beat_id"] for b in payload["beats"]] == ["B01", "B02"]
    assert "SOURCE BEATS (JSON; the same in every round)" in prefix and "One walks his dog." in prefix and "NATIVE CORRECTIONS" in prefix
    assert key == "7:review:fa"
    assert "قدم می‌زنه" in rows["B01"]["corrected"] and rows["B02"]["corrected"] is None
    assert rows["B02"]["facts"]["added"] == ["a court"] and rows["B01"]["facts"] == {"missing": [], "added": [], "changed": [], "certainty": []}
    assert rows["B01"]["back_translation"] == "the literal english" and rows["B01"]["problems"] == [{"type": "calque", "quote": "q", "why": "w"}]


def test_a_verify_call_takes_no_corrections_and_a_beat_the_reviewer_did_not_return_is_unchecked():
    rows, _ = review(Calls(lambda t: t + " x"), mode="verify")
    assert rows["B01"]["corrected"] is None and rows["B01"]["verdict"] == "storyteller"

    class Forgets(Calls):
        async def __call__(self, *a, **kw):
            data, res = await super().__call__(*a, **kw)
            return {"beats": data["beats"][:1]}, res

    rows, _ = review(Forgets())
    assert rows["B02"] == {"unchecked": True}


def test_beats_can_be_sent_in_chunks_when_the_config_asks_for_it(monkeypatch):
    monkeypatch.setattr(ai_config.spoken, "review_beats_per_call", 1)
    calls = Calls()
    _rows, n = review(calls)
    assert n == 2 and [len(p["beats"]) for _, _, p, _, _ in calls.seen] == [1, 1] and len({pre for *_, pre, _ in [(c[3], c[4]) for c in calls.seen]}) == 1


class Persian(SpokenGen):
    """A spoken text the reviewer fixes once."""

    def edit(self, text):
        return text.replace("walked to", "went to")


def test_the_spoken_stage_records_the_review_and_the_corrections_reach_the_text(db_session, monkeypatch):
    _case, _master, version = _narrate(db_session, monkeypatch, Persian(), language="fa")
    review_record = json.loads(version.critic_notes)["spoken"]["review"]
    assert review_record["changed"] == ["B01", "B02", "B03", "B04", "B05"] and review_record["kept_original"] == {} and review_record["rounds"] == 2
    assert "went to" in version.story_text and "walked to" not in version.story_text


class DramaGen(FakeGen):
    async def generate_structured(self, role, system, user, **extra):
        payload = json.loads(user)
        self.calls.append((role, payload))
        self.extras.append((role, extra.get("prefix"), extra.get("cache_key")))
        res = GenerationResult(text="{}", model="fake", provider="fake")
        if role != "spoken_reviewer":
            return await super().generate_structured(role, system, user, **extra)
        beats = [{"beat_id": b["beat_id"], "verdict": "storyteller", "back_translation": "", "facts": {}, "problems": [],
                  "corrected": b["text"].replace("آروم", "آرام", 1) if "—" not in b["text"] else b["text"].replace("—", "")} for b in payload["beats"]]
        return {"beats": beats}, res

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.extras = []

    async def generate_text(self, role, system, user, **extra):
        self.extras.append((role, extra.get("prefix"), extra.get("cache_key")))
        return await super().generate_text(role, system, user, **extra)


def test_the_dramas_spoken_lines_pass_the_reviewer_in_place_and_a_cut_off_line_keeps_its_dash():
    text = FIXTURE.read_text(encoding="utf-8")
    script = ScriptParser().parse(text)
    cut = next(line for line in script.lines() if line.unfinished)
    plain = next(line for line in script.lines() if "آروم" in line.text and not line.unfinished)
    new_text, record = asyncio.run(DramaWriter(gen=DramaGen()).native_review(script, "fa", text))
    assert "آرام" in plain.text and cut.text.endswith(("—", "–")) and plain.id in record["changed"]
    assert record["kept_original"][cut.id] == "a cut-off line must end with its dash" and cut.text in new_text and "آرام" in new_text
    assert record["model_calls"] == 1


def test_the_dramas_calls_share_their_prefix_and_carry_the_corrections(monkeypatch):
    gen = DramaGen(screenplay=["not a screenplay at all", FIXTURE.read_text(encoding="utf-8")])
    asyncio.run(DramaWriter(gen=gen).write("s", "fa", {"name": "Bill", "id": "p" * 20}, [{"name": "George", "id": "g" * 20}], 5))
    writes = [(p, k) for r, p, k in gen.extras if r == "drama_writer"]
    assert len(writes) == 2 and len({p for p, _ in writes}) == 1 and len({k for _, k in writes}) == 1
    assert "NATIVE CORRECTIONS" in writes[0][0] and "قدم می‌زنه" in writes[0][0] and writes[0][0].startswith("You write the screenplay")
    reviews = [(p, k) for r, p, k in gen.extras if r == "spoken_reviewer"]
    assert reviews and reviews[0][0] and "NATIVE CORRECTIONS" in reviews[0][0] and "SOURCE BEATS (JSON; the same in every round)" not in reviews[0][0]
