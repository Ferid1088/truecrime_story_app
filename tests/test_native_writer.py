"""Owner decision 2026-12-05: spoken Persian must read like a native speaker wrote it (not like English calques). The owner's corrections are data the writers and the
native editor read; a strong model that is not the writer edits each beat; its rewrite is taken only when it is safe; the audio drama's lines go through it too."""

import asyncio
import json

import pytest
from audiodrama_support import FIXTURE, FakeGen, install_test_pool
from test_spoken_audio import SpokenGen, _narrate, _with_blueprint

from app.agents import spoken as SP
from app.agents.spoken_review import SpokenReviewer
from app.audiodrama.agents import DramaWriter
from app.audiodrama.source import ActSource, CaseSource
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
    assert "NATIVE CORRECTIONS" in N.review_system_prompt("fa") and "(cut the sentence)" in N.corrections_block("fa")
    assert "NATIVE CORRECTIONS" not in writer_system_prompt("de") and N.corrections_block("de") == ""


def test_every_writer_is_told_to_write_natively_not_to_translate():
    for language in ("fa", "de", "en"):
        assert "WRITE IT NATIVELY" in writer_system_prompt(language)
    assert "ترجمه‌ی کلمه‌به‌کلمه" in writer_system_prompt("fa")


def test_one_reviewer_does_every_check_on_a_model_that_is_not_the_writers_and_is_the_strong_one():
    assert ai_config.model_for("spoken_reviewer") != ai_config.model_for("spoken_writer")
    assert ai_config.alias_for("spoken_reviewer") == "premium"              # owner decision: good model, less control; no cheaper model checks the text
    assert any("spoken_reviewer" in g.reviewers for g in ai_config.review_independence.all_groups())
    for old in ("spoken_meaning_checker", "spoken_style_critic", "spoken_addition_inspector", "spoken_grammar_fixer", "spoken_native_reviewer", "spoken_back_translator",
                "spoken_screener", "spoken_rewriter"):
        assert old not in ai_config.agents and old not in ai_config.generation_provider().routing
    assert ai_config.agents["spoken_reviewer"].role == "spoken_reviewer" and ai_config.agents["spoken_reviewer"].output == "json"


def test_the_light_flow_is_the_default_one_pass_no_verify_no_repair_rounds_no_back_translation():
    cfg = ai_config.spoken
    assert cfg.max_repair_iterations == 0 and cfg.review_verify is False and cfg.review_back_translation is False and cfg.review_beats_per_call == 0


def test_the_reviewers_prompt_names_every_check_and_answers_tiny():
    text = N.review_system_prompt("fa")
    for field in ("fact_missing", "fact_added", "fact_changed", "fact_certainty", "storyteller", "mixed", "newsreader"):
        assert field in text
    assert all(kind in text for kind in ai_config.native_writer_settings().kinds) and "کرد" in text
    task = N.reviewer_task("fa", "review")
    assert '{"beat_id": "B01", "ok": true}' in task and "nothing else" in task and '"back_translation"' not in task
    assert "SOURCE BEATS (JSON" not in N.review_prefix("fa", None) and "SOURCE BEATS (JSON; the same in every call)" in N.review_prefix("fa", {"B01": "text"})


def test_back_translation_is_asked_for_only_when_the_switch_is_on(monkeypatch):
    monkeypatch.setattr(ai_config.spoken, "review_back_translation", True)
    assert '"back_translation"' in N.reviewer_task("fa", "review")


def test_the_prefix_is_the_same_for_every_call_of_a_case_and_language_and_the_task_comes_after_it():
    source = {"B01": "One walks his dog."}
    assert N.review_prefix("fa", source) == N.review_prefix("fa", source)
    assert N.reviewer_task("fa", "review") != N.reviewer_task("fa", "verify")
    assert N.review_prefix("fa", source) != N.review_prefix("de", source)


def test_code_knows_the_owners_known_wrong_wording_without_a_model():
    found = N.known_wrong("fa", "ولی اون ظهر پلیس لندن رسماً اعلام می‌کنه که یه جسدِ کامل نبود.")
    assert {f["type"] for f in found} >= {"report_word", "missing_information"}
    assert all(f["native_says"] is not None for f in found)
    assert N.known_wrong("fa", "یه جمله‌ی کاملاً معمولی.") == [] and N.known_wrong("de", "رسماً اعلام می‌کنه") == []
    assert N.known_wrong("fa", "یکی داره می‌گ‌رده") == []                                    # not a match: a different word


def test_a_vowel_sign_does_not_hide_a_known_wrong_phrase():
    assert N.known_wrong("fa", "اون \u064eاعلام کرد\u0650 که")


def test_the_code_hands_its_findings_to_the_reviewer_and_says_nothing_about_a_clean_beat():
    clean = SpokenReviewer.code_findings("fa", "یه جمله‌ی ساده.")
    assert clean == {}
    found = SpokenReviewer.code_findings("fa", "پلیس اعلام کرد که ساعت 9 بود.")
    assert "stiff_phrases" in found and found["corrected_before_by_the_owner"][0]["type"] == "report_word"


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
    """The reviewer's model call as a test sees it: the one JSON agent. A beat is answered `ok` unless `rewrite` returns a corrected text or `facts` names a fact problem."""

    def __init__(self, rewrite=lambda t: None, facts=None, verdict="mixed"):
        self.rewrite, self.facts, self.verdict, self.seen = rewrite, facts or {}, verdict, []

    async def __call__(self, db, case_id, label, role, system, payload, prefix=None, cache_key=None):
        self.seen.append((role, system, payload, prefix, cache_key))
        beats = []
        for b in payload["beats"]:
            fixed, facts = self.rewrite(b["text"]), self.facts.get(b["beat_id"], [])
            if fixed is None and not facts:
                beats.append({"beat_id": b["beat_id"], "ok": True})
                continue
            beats.append({"beat_id": b["beat_id"], "ok": False, "verdict": self.verdict, "extra": "ignored",
                          "problems": [{"type": "calque", "quote": "q", "why": "ignored"}, *({"type": t, "quote": q} for t, q in facts)], **({"corrected": fixed} if fixed else {})})
        return {"beats": beats}, GenerationResult(text="{}", model=f"m/{role}", provider="fake")


BEATS = [{"id": "B01", "text": "یکی‌شون داره با سگش می‌گرده و چیزی بو می‌کنه توی پارک. " * 3 + "ساعت نُه صبحه."}, {"id": "B02", "text": "یه جمله‌ی دیگه."}]


def review(calls, mode="review", beats=BEATS, source=None):
    return asyncio.run(SpokenReviewer(calls).review(None, 7, "fa", beats, source, mode))


def test_one_call_answers_for_all_beats_tiny_with_a_stable_prefix_first():
    calls = Calls(lambda t: t.replace("می‌گرده", "قدم می‌زنه", 1) if "می‌گرده" in t else None, facts={"B02": [("fact_added", "a court")]})
    hints = {"B01": {"stiff_phrases": ["x"]}}
    rows, n = asyncio.run(SpokenReviewer(calls).review(None, 7, "fa", BEATS, {"B01": "One walks his dog.", "B02": "Another."}, "review", hints))
    assert n == 1 and len(calls.seen) == 1
    role, system, payload, prefix, key = calls.seen[0]
    assert role == "spoken_reviewer" and system.startswith("TASK: REVIEW") and payload["language"] == "fa" and [b["beat_id"] for b in payload["beats"]] == ["B01", "B02"]
    assert payload["beats"][0]["code_findings"] == {"stiff_phrases": ["x"]} and "code_findings" not in payload["beats"][1]
    assert "SOURCE BEATS (JSON; the same in every call)" in prefix and "One walks his dog." in prefix and "NATIVE CORRECTIONS" in prefix
    assert key == "7:review:fa"
    assert "قدم می‌زنه" in rows["B01"]["corrected"] and rows["B01"]["ok"] is False and rows["B01"]["verdict"] == "mixed"
    assert rows["B02"]["facts"]["added"] == ["a court"] and rows["B02"]["corrected"] is None and rows["B01"]["facts"] == {"missing": [], "added": [], "changed": [], "certainty": []}
    assert rows["B01"]["problems"][0] == {"type": "calque", "quote": "q", "why": ""}


def test_a_beat_without_a_problem_is_ok_and_counts_as_a_storyteller():
    rows, _ = review(Calls())
    assert rows["B01"] == {"ok": True, "verdict": "storyteller", "problems": [], "facts": {"missing": [], "added": [], "changed": [], "certainty": []}, "back_translation": "", "corrected": None}


def test_a_verify_call_takes_no_corrections_and_a_beat_the_reviewer_did_not_return_is_unchecked():
    rows, _ = review(Calls(lambda t: t + " x"), mode="verify")
    assert rows["B01"]["corrected"] is None and rows["B01"]["ok"] is False

    class Forgets(Calls):
        async def __call__(self, *a, **kw):
            data, res = await super().__call__(*a, **kw)
            return {"beats": data["beats"][:1]}, res

    rows, _ = review(Forgets())
    assert rows["B02"] == {"unchecked": True}


def test_beats_can_be_sent_in_chunks_that_share_one_prefix_when_the_config_asks_for_it(monkeypatch):
    monkeypatch.setattr(ai_config.spoken, "review_beats_per_call", 1)
    calls = Calls()
    _rows, n = review(calls, source={"B01": "a", "B02": "b"})
    assert n == 2 and [len(p["beats"]) for _, _, p, _, _ in calls.seen] == [1, 1] and len({c[3] for c in calls.seen}) == 1 and len({c[4] for c in calls.seen}) == 1


def test_the_verdict_hash_changes_with_the_beat_the_source_the_corrections_and_the_switches(corrections, monkeypatch):
    base = SpokenReviewer.review_hash("fa", "source", "text")
    assert base == SpokenReviewer.review_hash("fa", "source", "text")
    assert base != SpokenReviewer.review_hash("fa", "source", "text 2") and base != SpokenReviewer.review_hash("fa", "source 2", "text")
    assert base != SpokenReviewer.review_hash("de", "source", "text")
    N.add_correction("fa", "«غلط۲»", "«درست۲»", "calque", "why", path=_tmp_corrections())
    assert base != SpokenReviewer.review_hash("fa", "source", "text")
    monkeypatch.setattr(ai_config.spoken, "review_back_translation", True)
    assert SpokenReviewer.review_hash("fa", "source", "text") != base


def _tmp_corrections():
    import tempfile
    from pathlib import Path
    path = Path(tempfile.mkdtemp()) / "native_corrections.json"
    path.write_text(json.dumps({"native_corrections": {"fa": []}}), encoding="utf-8")
    return path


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
        beats = []
        for b in payload["beats"]:
            fixed = b["text"].replace("آروم", "آرام", 1) if "—" not in b["text"] else b["text"].replace("—", "")
            beats.append({"beat_id": b["beat_id"], "ok": True} if fixed == b["text"] else
                         {"beat_id": b["beat_id"], "ok": False, "verdict": "mixed", "problems": [{"type": "typo", "quote": "x"}], "corrected": fixed})
        return {"beats": beats}, res

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.extras = []

    async def generate_text(self, role, system, user, **extra):
        self.extras.append((role, extra.get("prefix"), extra.get("cache_key")))
        return await super().generate_text(role, system, user, **extra)


@pytest.fixture(autouse=True)
def test_pool(monkeypatch):
    install_test_pool(monkeypatch)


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
    one = CaseSource(case_id=0, plan_id=1, final_id=2, central_question="q", last_answer="a", withheld_names=[],
                     acts=[ActSource(id="act1", plan={"id": "act1"}, text="English", words=100)])
    drama = DramaWriter(gen=gen)
    drama.cfg = drama.cfg.model_copy(update={"narrator_share_max": 1.0, "min_speaking_roles": 1, "max_role_share": 1.0, "min_act_words_share": 0.0})
    asyncio.run(drama.write_acts(one, "fa", {"name": "Bill", "id": "p" * 20}, [{"name": "George", "id": "g" * 20}], 5))
    writes = [(p, k) for r, p, k in gen.extras if r == "drama_writer"]
    assert len(writes) == 2 and len({p for p, _ in writes}) == 1 and len({k for _, k in writes}) == 1
    assert "NATIVE CORRECTIONS" in writes[0][0] and "قدم می‌زنه" in writes[0][0] and writes[0][0].startswith("You write the screenplay")
    reviews = [(p, k) for r, p, k in gen.extras if r == "spoken_reviewer"]
    assert reviews and reviews[0][0] and "NATIVE CORRECTIONS" in reviews[0][0] and "SOURCE BEATS (JSON" not in reviews[0][0]


def _reviewer_calls(gen):
    return [(system, json.loads(user)) for role, system, user in gen.calls if role == "spoken_reviewer"]


class StiffInB02(SpokenGen):
    """The writer tells beat B02 with a written-language phrase that code knows."""

    async def generate_text(self, role, system, user, **extra):
        res = await super().generate_text(role, system, user, **extra)
        res.text = res.text.replace("[[ACT:B02]]\n\n", "[[ACT:B02]]\n\nSubsequently it began. ")
        return res


def test_code_hands_its_findings_to_the_reviewer_only_for_the_beats_it_flagged(db_session, monkeypatch):
    gen = StiffInB02()
    _case, _master, version = _narrate(db_session, monkeypatch, gen, repair_rounds=0)
    (system, payload), = _reviewer_calls(gen)
    findings = {b["beat_id"]: b.get("code_findings") for b in payload["beats"]}
    assert findings["B02"]["stiff_phrases"] == ["Subsequently"] and all(findings[i] is None for i in ("B01", "B03", "B04", "B05"))
    assert "stiff_phrases" in json.loads(version.critic_notes)["spoken"]["per_beat"]["B02"]["ear"]


def test_the_default_flow_is_one_reviewer_call_and_a_clean_beat_costs_only_an_ok(db_session, monkeypatch):
    gen = SpokenGen()
    case, v = _with_blueprint(db_session, monkeypatch)
    monkeypatch.setattr("app.agents.spoken.get_generation_provider", lambda: gen)
    version = asyncio.run(SP.SpokenNarrator().create(db_session, case, v, "en"))
    assert [role for role, _, _ in gen.calls] == ["spoken_writer", "spoken_reviewer"]
    answers = asyncio.run(gen.generate_structured("spoken_reviewer", 'TASK: REVIEW in mode "review"', json.dumps({"language": "en", "beats": [{"beat_id": "B01", "text": "He walked."}]})))[0]
    assert answers == {"beats": [{"beat_id": "B01", "ok": True}]}
    notes = json.loads(version.critic_notes)["spoken"]
    assert notes["review"]["rounds"] == 1 and notes["review"]["model_calls"] == 1 and notes["review"]["cached"] == [] and notes["repair_iterations"] == 0


def test_a_rerun_never_reviews_a_beat_again_whose_text_source_style_and_corrections_are_the_same(db_session, monkeypatch):
    case, v = _with_blueprint(db_session, monkeypatch)
    first = SpokenGen()
    monkeypatch.setattr("app.agents.spoken.get_generation_provider", lambda: first)
    asyncio.run(SP.SpokenNarrator().create(db_session, case, v, "en"))
    second = SpokenGen()
    monkeypatch.setattr("app.agents.spoken.get_generation_provider", lambda: second)
    version = asyncio.run(SP.SpokenNarrator().create(db_session, case, v, "en"))
    assert [role for role, _, _ in second.calls] == ["spoken_writer"], "the writer is asked again, the reviewer is not"
    review = json.loads(version.critic_notes)["spoken"]["review"]
    assert review["cached"] == ["B01", "B02", "B03", "B04", "B05"] and review["model_calls"] == 0 and review["rounds"] == 0
    assert json.loads(version.critic_notes)["quality_gates"] == {"pass": True, "failures": []}


def test_a_changed_beat_is_reviewed_again_while_the_others_keep_their_verdict(db_session, monkeypatch):
    case, v = _with_blueprint(db_session, monkeypatch)
    monkeypatch.setattr("app.agents.spoken.get_generation_provider", lambda: SpokenGen())
    asyncio.run(SP.SpokenNarrator().create(db_session, case, v, "en"))
    second = StiffInB02()
    monkeypatch.setattr("app.agents.spoken.get_generation_provider", lambda: second)
    asyncio.run(SP.SpokenNarrator().create(db_session, case, v, "en"))
    (system, payload), = _reviewer_calls(second)
    assert [b["beat_id"] for b in payload["beats"]] == ["B02"]


def test_a_beat_that_still_has_a_problem_or_an_unverified_fix_is_never_reused(db_session, monkeypatch):
    case, v = _with_blueprint(db_session, monkeypatch)
    monkeypatch.setattr("app.agents.spoken.get_generation_provider", lambda: SpokenGen(style_rounds=[{"B02": "mixed"}]))
    version = asyncio.run(SP.SpokenNarrator().create(db_session, case, v, "en"))
    per_beat = json.loads(version.critic_notes)["spoken"]["per_beat"]
    assert per_beat["B02"]["flag"] == "fix" and per_beat["B02"]["unverified_fix"] is True and per_beat["B01"]["flag"] == "ok"
    second = SpokenGen()
    monkeypatch.setattr("app.agents.spoken.get_generation_provider", lambda: second)
    asyncio.run(SP.SpokenNarrator().create(db_session, case, v, "en"))
    (system, payload), = _reviewer_calls(second)
    assert [b["beat_id"] for b in payload["beats"]] == ["B02"]


def test_every_call_of_a_case_and_language_shares_the_prefix_and_the_cache_key_in_review_and_verify(db_session, monkeypatch):
    monkeypatch.setattr(ai_config.spoken, "review_verify", True)
    gen = SpokenGen(style_rounds=[{"B02": "mixed"}])
    _narrate(db_session, monkeypatch, gen, repair_rounds=0)
    reviews = [(p, k) for r, p, k in gen.extras if r == "spoken_reviewer"]
    assert len(reviews) == 2 and len({p for p, _ in reviews}) == 1 and len({k for _, k in reviews}) == 1
