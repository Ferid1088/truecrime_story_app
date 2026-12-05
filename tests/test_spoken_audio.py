"""Spoken storytelling adaptation, review groups, audio director,
directed performance, music placement and the documentary mix.

Model calls are scripted fakes; FFmpeg runs for the mix (system
requirement of the documentary engine)."""
import asyncio
import copy
import json
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from test_blueprint_performance import (
    PACK,
    SECTIONS,
    _director,
    _good,
    _no_contradiction,
    _story,
)

from app.agents.story import _parse_sections, stored_sections
from app.core.ai_config import AIConfig, ai_config, load_raw_config
from app.documentary import spoken as SP
from app.documentary.audio_director import (
    AudioDirector,
    director_system_prompt,
    validate_audio_plan,
)
from app.documentary.blueprint import latest_blueprint, validate_blueprint
from app.documentary.music import (
    DocumentaryMixer,
    MusicLibrary,
    _tone_shaping,
    plan_placements,
)
from app.documentary.performance import build_directed_performance
from app.providers.generation.base import GenerationResult

needs_ffmpeg = pytest.mark.skipif(
    not shutil.which("ffmpeg"), reason="ffmpeg is required for audio tests")


def _raw() -> dict:
    return load_raw_config()


def _routing(raw):
    return raw["generation_providers"]["apimaster"]["routing"]


# ---------------------------------------------------------------------------
# review independence: one group per pipeline
# ---------------------------------------------------------------------------


def test_the_spoken_reviewer_never_judges_with_the_writer_model():
    writer = ai_config.model_for("spoken_writer")
    assert writer != ai_config.model_for("spoken_reviewer")
    assert writer not in ai_config.fallback_models_for("spoken_reviewer")
    # strict group: the writer never falls back to the reviewer's model either
    assert ai_config.model_for("spoken_reviewer") not in ai_config.fallback_models_for("spoken_writer")


def test_group_reviewer_on_its_author_model_is_a_config_error():
    raw = _raw()
    _routing(raw)["spoken_reviewer"] = _routing(raw)["spoken_writer"]
    with pytest.raises(Exception, match="also writes"):
        AIConfig.model_validate(raw)


def test_groups_are_independent_of_each_other():
    raw = _raw()
    # A story reviewer may share the spoken writer's model: it never
    # judges spoken text.
    # (the spoken critics are moved to the other model so that the spoken
    # group itself stays independent)
    _routing(raw)["grounding_validator"] = _routing(raw)["spoken_writer"]
    _routing(raw)["spoken_reviewer"] = "premium"
    cfg = AIConfig.model_validate(raw)
    assert cfg.model_for("spoken_writer") == cfg.model_for("grounding_validator")


@pytest.mark.parametrize("mutate, match", [
    (lambda ri: ri["groups"][0]["reviewers"].append("no_such_role"), "unknown roles"),
    (lambda ri: ri["groups"][0]["authors"].append("spoken_reviewer"),
     "both author and reviewer"),
])
def test_group_config_errors(mutate, match):
    raw = _raw()
    mutate(raw["review_independence"])
    with pytest.raises(Exception, match=match):
        AIConfig.model_validate(raw)


def test_non_strict_group_keeps_the_authors_normal_fallback():
    raw = _raw()
    raw["review_independence"]["groups"][0]["strict"] = False
    cfg = AIConfig.model_validate(raw)
    gp = cfg.generation_provider()
    alias = gp.routing["spoken_writer"]
    expected = [gp.models[a] for a in gp.fallbacks.get(alias, []) if a != alias]
    assert cfg.fallback_models_for("spoken_writer") == expected


# ---------------------------------------------------------------------------
# spoken helpers
# ---------------------------------------------------------------------------


def test_clean_writer_output_drops_comments_to_the_user():
    raw = ("Your message had no instruction, so I assumed...\n\n---\n\n"
           "[[ACT:B01]]\n\nFirst beat.\n\n[[ACT:B02]]\n\nSecond beat.\n\n---\n\n"
           "**Changes**\n- B01: tightened")
    text, issues = SP.clean_writer_output(raw)
    assert text == "[[ACT:B01]]\n\nFirst beat.\n\n[[ACT:B02]]\n\nSecond beat."
    assert issues == ["lead_in_removed", "trailing_notes_removed"]
    assert not SP.has_meta_text(text)
    assert SP.has_meta_text("Fine.\n\n**Changes**")
    assert SP.clean_writer_output("[[ACT:B01]]\n\nClean.") == ("[[ACT:B01]]\n\nClean.", [])


def test_read_aloud_metrics():
    long = " ".join(["word"] * 30) + "."
    m = SP.read_aloud_metrics(
        f"It is understood that he left. {long}\n\nShe stayed home.", "en")
    assert m["sentences"] == 3 and len(m["long_sentences"]) == 1
    assert m["long_sentence_share"] == round(1 / 3, 3)
    assert "It is understood" in m["stiff_phrases"]
    ar = SP.read_aloud_metrics("تمّ تفتيش البيت من قِبَل الشرطة. تمكّن الرجل من الهرب.", "ar")
    assert set(ar["stiff_phrases"]) == {"تمّ", "من قِبَل"}  # not "تمكّن"


@pytest.mark.parametrize("lang, needle", [
    ("en", "Here's the thing"), ("de", "Die Polizei ermittelte lange"),
    ("fa", "پلیس مدت‌ها روی این ماجرا کار کرد. و آخرش"), ("ar", "حقّقت الشرطة طويلًا"),
])
def test_writer_prompt_is_native_per_language(lang, needle):
    prompt = SP.writer_system_prompt(lang)
    assert needle in prompt
    assert "REBUILD, DON'T POLISH" in prompt
    limit = ai_config.spoken.max_sentence_words[lang]
    assert f"{limit} words" in prompt
    assert "if_mentioned_keep_uncertain" in prompt
    # the text is already in the film's own language: never told as a translation
    assert "never as a translation" not in prompt and "{source_note}" not in prompt


def test_persian_is_told_in_colloquial_persian_script():
    prompt = SP.writer_system_prompt("fa")
    assert "خونواده" in prompt and "می‌گه" in prompt
    from app.documentary.native import review_system_prompt

    assert "خونواده" in review_system_prompt("fa")


def test_beat_sections_follow_the_blueprint():
    bp = validate_blueprint(_good(), SECTIONS, PACK)[0]
    beats = SP.beat_sections(SECTIONS, bp)
    assert [b["id"] for b in beats] == ["B01", "B02", "B03", "B04", "B05"]
    assert beats[1]["text"].split()[0] == "a2" and "a3" in beats[1]["text"]
    assert beats[3]["text"].startswith("b1")


# ---------------------------------------------------------------------------
# SpokenNarrator with scripted models
# ---------------------------------------------------------------------------


def _told(text: str, extra: str = "") -> str:
    """Same facts 'told': short sentences, same word count per paragraph."""
    out = []
    for para in [p for p in text.split("\n\n") if p.strip()]:
        n = len(para.split())
        tag = "".join(c for c in para.split()[0] if not c.isdigit()) or "Then"      # a told text has its numbers in words
        sents = [f"{tag} walked to the old house." for _ in range(max(n // 6, 1))]
        out.append(" ".join(sents))
    if extra:
        out[-1] += " " + extra
    return "\n\n".join(out)


class SpokenGen:
    """Writer: tells each beat; can open with a comment to the 'user' once. Reviewer (one call per round, answering every check): verdicts from a script (per review round, default
    storyteller), facts flagged by `meaning_flags` and `additions`, and a corrected beat where something can be fixed."""

    double = False                      # tells every beat twice (a story told far longer than its script)

    def __init__(self, style_rounds=(), lead_in=False, short=False, meaning_flags=(), additions=None):
        self.meaning_flags = set(meaning_flags)
        self.additions = dict(additions or {})          # beat id -> what the retelling "adds"; the reviewer flags it and removes it from its corrected beat
        self.style_rounds = list(style_rounds)
        self.lead_in = lead_in
        self.short = short
        self.calls: list[tuple[str, str, str]] = []
        self.extras: list[tuple[str, str | None, str | None]] = []       # (role, prefix, cache_key) of every call

    def is_configured(self):
        return True

    def edit(self, text: str) -> str:
        """What the reviewer of the fake would correct in a beat's words (nothing: a text with nothing wrong is not returned corrected)."""
        return text

    @staticmethod
    def _sources(prefix: str | None) -> dict[str, str]:
        if not prefix or "SOURCE BEATS" not in prefix:
            return {}
        return {b["beat_id"]: b["source"] for b in json.loads(prefix.split("SOURCE BEATS (JSON; the same in every call)\n", 1)[1])}

    async def generate_text(self, role, system, user, **extra):
        self.calls.append((role, system, user))
        self.extras.append((role, extra.get("prefix"), extra.get("cache_key")))
        payload = json.loads(user)
        pairs = [(s["id"], _told(s["text"]) + (("\n\n" + _told(s["text"])) if self.double else "")) for s in _parse_sections(payload["script"])]
        if self.short:
            pairs = [(i, " ".join(t.split()[: len(t.split()) // 2]) + ".") for i, t in pairs]
        text = "\n\n".join(f"[[ACT:{i}]]\n\n{t}" for i, t in pairs)
        if self.lead_in:
            self.lead_in = False
            text = f"Sure! Here is the narration.\n\n{text}\n\n---\n\n**Changes**\n- all"
        return GenerationResult(text=text, model="m/spoken-writer", provider="fake")

    async def generate_structured(self, role, system, user, **extra):
        self.calls.append((role, system, user))
        self.extras.append((role, extra.get("prefix"), extra.get("cache_key")))
        payload = json.loads(user)
        assert role == "spoken_reviewer", role
        mode = mode_of(system)
        sources = self._sources(extra.get("prefix"))
        verdicts = self.style_rounds.pop(0) if self.style_rounds and mode == "review" else {}
        rows = []
        for b in payload["beats"]:
            beat_id, text = b["beat_id"], b["text"]
            added = [self.additions[beat_id]] if self.additions.get(beat_id) and self.additions[beat_id] in text else []
            verdict = verdicts.get(beat_id, "storyteller")
            corrected = None
            problems = [{"type": "fact_added", "quote": a} for a in added] + ([{"type": "fact_changed", "quote": "a relative"}] if beat_id in self.meaning_flags else [])
            if added:
                corrected = text.replace(self.additions[beat_id], "").strip()
            elif (b.get("code_findings") or {}).get("too_long_tell_it_in_at_most_words"):
                corrected = _told(sources[beat_id])
                problems.append({"type": "stiff_phrase", "quote": ""})
            elif verdict != "storyteller":
                corrected = text + " That part is fixed now."
            elif self.edit(text) != text:
                corrected = self.edit(text)
                problems.append({"type": "grammar", "quote": "x"})
            if verdict != "storyteller" and not any(p["type"] == "stiff_phrase" for p in problems):
                problems.append({"type": "stiff_phrase", "quote": "walked"})
            if not problems:
                rows.append({"beat_id": beat_id, "ok": True})
                continue
            rows.append({"beat_id": beat_id, "ok": False, "verdict": verdict, "problems": problems, **({"corrected": corrected} if corrected and mode == "review" else {})})
        return {"beats": rows}, GenerationResult(text="{}", model=f"m/{role}", provider="fake")


def mode_of(system: str) -> str:
    """The mode a review call was asked for (it stands in the task line after the shared prefix)."""
    return "verify" if system.startswith('TASK: REVIEW in mode "verify"') else "review"


def _with_blueprint(db, monkeypatch):
    case, v = _story(db)
    _director(monkeypatch, [_no_contradiction(_good())])
    from app.documentary.blueprint import NarrativeDirector
    asyncio.run(NarrativeDirector().create(db, case, v))
    return case, v


def _narrate(db, monkeypatch, gen, language="en", case_v=None, repair_rounds=3):
    """The repair rounds are off in the shipped config (each text is written once); these tests of the repair itself switch them on."""
    monkeypatch.setattr(ai_config.spoken, "max_repair_iterations", repair_rounds)
    case, v = case_v or _with_blueprint(db, monkeypatch)
    monkeypatch.setattr("app.agents.spoken.get_generation_provider", lambda: gen)
    return case, v, asyncio.run(SP.SpokenNarrator().create(db, case, v, language))


class FailsOnce(SpokenGen):
    """The provider stops (like a 503) on the n-th model call, once."""

    def __init__(self, fail_at: int, **kw):
        super().__init__(**kw)
        self.fail_at, self.seen = fail_at, 0

    async def _maybe_fail(self):
        self.seen += 1
        if self.seen == self.fail_at:
            raise RuntimeError("503 overloaded")

    async def generate_text(self, role, system, user, **extra):
        await self._maybe_fail()
        return await super().generate_text(role, system, user, **extra)

    async def generate_structured(self, role, system, user, **extra):
        await self._maybe_fail()
        return await super().generate_structured(role, system, user, **extra)


def test_a_run_that_stops_on_a_provider_error_continues_without_paying_again(db_session, monkeypatch, tmp_path):
    case, v = _with_blueprint(db_session, monkeypatch)
    monkeypatch.setattr(ai_config.spoken, "max_repair_iterations", 1)             # the repair round is the third call, the one that fails
    first = FailsOnce(fail_at=3, style_rounds=[{"B02": "mixed"}])
    monkeypatch.setattr("app.agents.spoken.get_generation_provider", lambda: first)
    with pytest.raises(RuntimeError, match="503"):
        asyncio.run(SP.SpokenNarrator(resume_dir=tmp_path).create(db_session, case, v, "en"))
    kept = len(list(tmp_path.glob("*.json")))
    assert kept == 2, "the writer's answer and the first review before the failure are kept"
    second = SpokenGen()
    monkeypatch.setattr("app.agents.spoken.get_generation_provider", lambda: second)
    sv = asyncio.run(SP.SpokenNarrator(resume_dir=tmp_path).create(db_session, case, v, "en"))
    assert sv.kind == "spoken"
    plain = SpokenGen(style_rounds=[{"B02": "mixed"}])
    monkeypatch.setattr("app.agents.spoken.get_generation_provider", lambda: plain)
    asyncio.run(SP.SpokenNarrator().create(db_session, case, v, "en"))
    assert len(second.calls) == len(plain.calls) - kept, "only what was missing was asked again"


def test_spoken_version_is_told_beat_by_beat(db_session, monkeypatch):
    gen = SpokenGen(style_rounds=[{"B02": "mixed", "B03": "mixed"}], lead_in=True)
    case, master, sv = _narrate(db_session, monkeypatch, gen)
    notes = json.loads(sv.critic_notes)
    spoken = notes["spoken"]
    assert sv.kind == "spoken" and sv.master_version_id == master.id
    assert [s["id"] for s in stored_sections(sv)] == ["B01", "B02", "B03", "B04", "B05"]
    assert notes["quality_gates"] == {"pass": True, "failures": []}
    # the writer's comment to the 'user' never reaches the narration
    assert "Sure!" not in sv.story_text and "**" not in sv.story_text
    assert spoken["write_log"] == ["meta_output_retry_B01"]
    # two of five beats are mixed: the reviewer corrects them in round one and reads only those two again in round two
    reviews = [json.loads(u) for r, _, u in gen.calls if r == "spoken_reviewer"]
    assert [[b["beat_id"] for b in r["beats"]] for r in reviews] == [["B01", "B02", "B03", "B04", "B05"], ["B02", "B03"]]
    assert {mode_of(sy) for r, sy, _ in gen.calls if r == "spoken_reviewer"} == {"review"} and spoken["repair_iterations"] == 1
    assert spoken["review"]["corrected"] == {"B02": 1, "B03": 1} and spoken["review"]["changed"] == ["B02", "B03"]
    assert spoken["per_beat"]["B02"]["verdict"] == "storyteller" and spoken["per_beat"]["B02"]["back_translation"] == ""          # no back-translation unless the switch is on
    assert "That part is fixed now." in stored_sections(sv)[1]["text"]
    assert all(s.startswith("TASK:") for r, s, _ in gen.calls if r == "spoken_writer")
    assert sv.native_quality_score == 100.0
    struct = json.loads(sv.narrative_structure)
    assert struct["blueprint_id"] == latest_blueprint(db_session, master.id).id


@pytest.mark.parametrize("language", ["fa", "ar"])
def test_the_story_meaning_check_covers_every_beat_in_fa_and_ar(db_session, monkeypatch, language):
    """Part A6(5): the fact check of the narration runs for the Persian and the Arabic version on
    all beats, in the language's own text (the host's meaning check is a separate prompt)."""
    gen = SpokenGen()
    _, _, sv = _narrate(db_session, monkeypatch, gen, language)
    checks = [json.loads(u) for r, _, u in gen.calls if r == "spoken_reviewer"]
    seen = {b["beat_id"] for c in checks for b in c["beats"]}
    assert seen == {"B01", "B02", "B03", "B04", "B05"}
    assert all(c["language"] == language for c in checks)
    assert json.loads(sv.critic_notes)["spoken"]["per_beat"]["B05"]["meaning_ok"] is True


def test_newsreader_tone_fails_the_gates(db_session, monkeypatch):
    stubborn = {"B03": "newsreader", "B04": "newsreader"}
    gen = SpokenGen(style_rounds=[stubborn] * 10)
    _, _, sv = _narrate(db_session, monkeypatch, gen)
    gates = json.loads(sv.critic_notes)["quality_gates"]
    assert not gates["pass"]
    assert {"newsreader_tone", "not_enough_storytelling"} <= set(gates["failures"])
    spoken = json.loads(sv.critic_notes)["spoken"]
    # a beat is corrected at most max_repairs_per_beat times, then the gates judge it
    assert spoken["repair_iterations"] == ai_config.spoken.max_repairs_per_beat


def test_lost_content_fails_the_duration_gate(db_session, monkeypatch):
    _, _, sv = _narrate(db_session, monkeypatch, SpokenGen(short=True))
    assert "duration_out_of_range" in json.loads(sv.critic_notes)["quality_gates"]["failures"]


def test_spoken_needs_a_blueprint_and_a_configured_language(db_session, monkeypatch):
    case, v = _story(db_session)
    gen = SpokenGen()
    monkeypatch.setattr("app.agents.spoken.get_generation_provider", lambda: gen)
    with pytest.raises(RuntimeError, match="blueprint"):
        asyncio.run(SP.SpokenNarrator().create(db_session, case, v, "en"))
    with pytest.raises(ValueError, match="not configured"):
        asyncio.run(SP.SpokenNarrator().create(db_session, case, v, "xx"))
    assert gen.calls == []


def test_spoken_blueprint_makes_every_beat_an_act(db_session, monkeypatch):
    _, _, sv = _narrate(db_session, monkeypatch, SpokenGen())
    bp = SP.spoken_blueprint(db_session, sv)
    assert [(b["id"], b["act_id"]) for b in bp["beats"]] == [
        (f"B0{i}", f"B0{i}") for i in range(1, 6)]
    assert all(b["paragraphs"][0] == 1 for b in bp["beats"])


# ---------------------------------------------------------------------------
# audio director: validator + create
# ---------------------------------------------------------------------------


def _bp():
    return validate_blueprint(_good(), SECTIONS, PACK)[0]


def _plan_item(bid, kind, seconds=None, **kw):
    return {"beat_id": bid, "paragraph_breath": "normal", "bed": "mystery",
            "bed_level": "very_low",
            "after": {"type": kind, "seconds": seconds, "mood": kw.get("mood", "mystery")}}


def test_audio_plan_structural_rules_and_clamps(monkeypatch):
    # (chapter cards force chapter breaks at act ends: tested separately)
    monkeypatch.setattr(ai_config.chapters, "enabled", False)
    raw = {"beats": [
        _plan_item("B01", "sting", 3),              # hook is not a turn
        _plan_item("B02", "emotional_moment", 60),  # load medium: ok, clamped
        _plan_item("B03", "end"),                   # end only at the last beat
        _plan_item("B04", "breath", 0.2),           # clamped up
        _plan_item("B05", "breath", 1),             # last beat ends the film
    ]}
    plan, rep = validate_audio_plan(raw, _bp())
    after = {pb["beat_id"]: pb["after"] for pb in plan["beats"]}
    lo, hi = ai_config.audio_direction.transitions["emotional_moment"]
    assert after["B01"]["type"] == "breath"
    assert after["B02"]["type"] == "emotional_moment" and after["B02"]["seconds"] == hi
    assert after["B03"]["type"] == "breath"
    assert after["B04"]["seconds"] == ai_config.audio_direction.transitions["breath"][0]
    assert after["B05"] == {"type": "end", "seconds": 0.0, "mood": "mystery"}
    reasons = {a.get("reason") for a in rep["adjustments"]}
    assert {"sting_needs_a_turn", "end_only_at_last_beat", "last_beat_ends_film"} <= reasons
    assert rep["status"] == "valid"


def test_audio_plan_missing_beats_and_empty_plans():
    plan, rep = validate_audio_plan({"beats": [_plan_item("B01", "breath", 1)]}, _bp())
    assert rep["status"] == "needs_review"
    assert {w["code"] for w in rep["warnings"]} == {"beat_missing_in_plan"}
    assert plan["beats"][1]["after"]["type"] == "breath"
    _, rep = validate_audio_plan({}, _bp())
    assert rep["status"] == "invalid" and rep["errors"][0]["code"] == "no_plan"


def test_music_moments_stay_special(monkeypatch):
    # (chapter cards force chapter breaks at act ends: tested separately)
    monkeypatch.setattr(ai_config.chapters, "enabled", False)
    cfg = ai_config.audio_direction.model_copy(update={
        "min_seconds_between_music_moments": 1000.0, "max_music_only_share": 0.5})
    raw = {"beats": [_plan_item("B01", "music_bridge", 5),
                     _plan_item("B02", "music_bridge", 5),   # too soon
                     _plan_item("B03", "music_bridge", 5),   # reveal: protected
                     _plan_item("B04", "breath", 1), _plan_item("B05", "end")]}
    plan, _ = validate_audio_plan(raw, _bp(), cfg)
    kinds = [pb["after"]["type"] for pb in plan["beats"]]
    assert kinds == ["music_bridge", "breath", "music_bridge", "breath", "end"]


def test_director_prompt_asks_for_rhythm():
    prompt = director_system_prompt()
    assert "three or four minutes" in prompt and "scene changes" in prompt


class PlanGen:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    def is_configured(self):
        return True

    async def generate_structured(self, role, system, user):
        self.calls.append((role, json.loads(user)))
        return copy.deepcopy(self.outputs.pop(0)), GenerationResult(
            text="{}", model="m/audio", provider="fake")


def _good_plan():
    return {"notes": "arc", "beats": [
        _plan_item("B01", "breath", 1.2), _plan_item("B02", "breath", 1.2),
        _plan_item("B03", "sting", 2.5), _plan_item("B04", "music_bridge", 5),
        _plan_item("B05", "end")]}


def test_audio_director_repairs_an_empty_plan(db_session, monkeypatch):
    case, v = _with_blueprint(db_session, monkeypatch)
    gen = PlanGen([{}, _good_plan()])
    monkeypatch.setattr("app.agents.audio_plan.get_generation_provider",
                        lambda: gen)
    row = asyncio.run(AudioDirector().create(
        db_session, case, latest_blueprint(db_session, v.id)))
    assert [r for r, _ in gen.calls] == ["audio_director", "audio_director"]
    assert gen.calls[1][1]["errors_to_fix"][0]["code"] == "no_plan"
    assert row.status == "valid" and row.version == 1
    assert json.loads(row.validation_json)["repair_iterations"] == 1


# ---------------------------------------------------------------------------
# directed performance
# ---------------------------------------------------------------------------


def test_directed_performance_breathes_and_follows_the_plan():
    plan = {"beats": [
        _plan_item("B01", "breath", 0.5),            # older plan: clamped up
        _plan_item("B02", "breath", 1.2),
        _plan_item("B03", "music_bridge", 5),
        _plan_item("B04", "silence", 2.5),
        _plan_item("B05", "end"),
    ]}
    plan["beats"][1]["bed"] = "tension"
    script = build_directed_performance(SECTIONS, "en", _bp(), plan)
    blocks = script["blocks"]
    by_beat = {}
    for b in blocks:
        by_beat.setdefault(b["beats"][0]["beat_id"], []).append(b)
    breath_lo = ai_config.audio_direction.transitions["breath"][0]
    jitter = ai_config.performance.pause_jitter
    b01_end = by_beat["B01"][-1]
    assert b01_end["pause_after_kind"] == "breath"
    assert b01_end["transition"]["seconds"] == breath_lo
    assert breath_lo * 1000 * (1 - jitter) - 1 <= b01_end["pause_after_ms"] \
        <= breath_lo * 1000 * (1 + jitter) + 1
    # B02 spans two paragraphs (each ~24 s): a speaker's breath between
    normal = ai_config.audio_direction.paragraph_breath_ms["normal"]
    para = [b for b in by_beat["B02"] if b["pause_after_kind"] == "paragraph"]
    assert para and all(normal * (1 - jitter) - 1 <= b["pause_after_ms"]
                        <= normal * (1 + jitter) + 1 for b in para)
    bridge_lo = ai_config.audio_direction.transitions["music_bridge"][0]
    assert by_beat["B03"][-1]["pause_after_kind"] == "music_bridge"
    assert by_beat["B03"][-1]["pause_after_ms"] == int(max(5.0, bridge_lo) * 1000)
    assert by_beat["B04"][-1]["pause_after_kind"] == "silence"
    assert blocks[-1]["pause_after_kind"] == "end" and blocks[-1]["pause_after_ms"] == 0
    assert script["directed"] and script["beat_audio"]["B02"]["bed"] == "tension"
    # no word lost or added
    told = " ".join(b["text"] for b in blocks).split()
    assert told == " ".join(s["text"] for s in SECTIONS).split()


# ---------------------------------------------------------------------------
# music placement + mix
# ---------------------------------------------------------------------------


def _timeline():
    return {"duration_seconds": 100.0, "timeline": {"beats": [
        {"beat_id": "B01", "start": 0.0, "end": 20.0},
        {"beat_id": "B02", "start": 21.0, "end": 40.0},
        {"beat_id": "B03", "start": 46.0, "end": 70.0},
        {"beat_id": "B04", "start": 72.5, "end": 90.0},
        {"beat_id": "B05", "start": 93.0, "end": 100.0},
    ]}}


def _beat_audio():
    return {"beat_audio": {
        "B01": {"bed": "mystery", "bed_level": "very_low",
                "after": {"type": "breath", "seconds": 1.0}},
        "B02": {"bed": "mystery", "bed_level": "very_low",
                "after": {"type": "music_bridge", "seconds": 6.0, "mood": "mystery"}},
        "B03": {"bed": "none", "bed_level": "very_low",
                "after": {"type": "silence", "seconds": 2.5}},
        "B04": {"bed": "tension", "bed_level": "low",
                "after": {"type": "sting", "seconds": 3.0, "mood": "tension"}},
        "B05": {"bed": "none", "after": {"type": "end", "seconds": 0.0}},
    }}


def test_plan_placements(monkeypatch):
    # The layout with beds under the narration (opt-in since narration
    # stays clean by default; see test_music_director.py).
    monkeypatch.setattr(ai_config.audio_direction, "beds_under_narration", True)
    places = plan_placements(_timeline(), _beat_audio())
    roles = [(p["role"], p.get("beats") or p.get("after_beat")) for p in places]
    assert roles == [("bed", ["B01", "B02"]), ("music_bridge", "B02"),
                     ("silence", "B03"), ("bed", ["B04"]), ("sting", "B04")]
    bed, bridge, silence, bed2, sting = places
    assert bed["start"] == 0.0 and bed["duration"] == pytest.approx(40.6)
    lv = ai_config.audio_direction.bed_levels_db
    assert bed["level_db"] == lv["very_low"] and bed2["level_db"] == lv["low"]
    # the bridge starts softly under the last words and fades under the next
    lead = ai_config.audio_direction.music_lead_seconds
    tail = ai_config.audio_direction.music_tail_seconds
    assert bridge["start"] == pytest.approx(40.0 - lead)
    assert bridge["duration"] == pytest.approx(6.0 + lead + tail)
    assert silence["level_db"] == ai_config.audio_direction.room_tone_level_db
    assert silence["duration"] == pytest.approx(2.5)
    assert sting["start"] == 90.0 and sting["fade_in"] < 0.1


def test_tone_shaping_leaves_room_for_the_voice():
    assert "equalizer=f=2500" in _tone_shaping("bed")
    assert "lowpass" in _tone_shaping("silence")
    assert _tone_shaping("music_bridge") == ""


def _sine_mp3(seconds: float, freq: int) -> bytes:
    out = Path(f"/tmp/cue_{uuid.uuid4().hex}.mp3")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    f"sine=frequency={freq}:duration={seconds}:sample_rate=44100",
                    "-ac", "2", "-c:a", "libmp3lame", "-b:a", "128k", str(out)],
                   check=True)
    data = out.read_bytes()
    out.unlink()
    return data


class FakeSound:
    def __init__(self):
        self.calls = []

    async def generate(self, prompt, seconds, loop, influence):
        from mock_payload import music_request_payload, provider_request

        self.calls.append((prompt, seconds, loop))
        fingerprint = provider_request(
            "music", "generate", None, "music",
            request=music_request_payload(prompt, seconds, loop, influence),
        )
        frequency = 220 + int(fingerprint[:4], 16) % 1000
        return _sine_mp3(seconds, frequency), int(seconds * 11)


@needs_ffmpeg
def test_documentary_mix(tmp_path, monkeypatch):
    monkeypatch.setattr(ai_config.music_library, "dir", str(tmp_path / "lib"))
    out = tmp_path / "v1"
    out.mkdir()
    sr = ai_config.loudness.sample_rate
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    f"sine=frequency=200:duration=30:sample_rate={sr}",
                    "-ac", "1", "-c:a", "pcm_s16le", str(out / "narration.wav")],
                   check=True)
    manifest = {"duration_seconds": 30.0, "timeline": {"beats": [
        {"beat_id": "B01", "start": 0.0, "end": 12.0},
        {"beat_id": "B02", "start": 17.0, "end": 30.0}]}}
    script = {"beat_audio": {
        "B01": {"bed": "mystery", "bed_level": "very_low",
                "after": {"type": "music_bridge", "seconds": 5.0, "mood": "mystery"}},
        "B02": {"bed": "none", "after": {"type": "end", "seconds": 0.0}}}}
    sound = FakeSound()
    mixer = DocumentaryMixer(MusicLibrary(provider=sound))
    result = asyncio.run(mixer.mix(manifest, script, out))
    from app.documentary import audio as A

    # clean narration: the requested bed is not placed; the bridge sits
    # in the gap between the words
    assert [p["role"] for p in result["placements"]] == ["music_bridge"]
    bridge = result["placements"][0]
    assert bridge["start"] >= 12.0 and bridge["start"] + bridge["duration"] <= 17.0
    assert bridge["track_code"] and bridge["selection_reason"]
    assert result["music_characters_paid"] > 0 and len(sound.calls) == 1
    final = out / "documentary.wav"
    assert final.exists() and (out / "documentary.mp3").exists()
    assert A.probe_duration(final) == pytest.approx(30.0, abs=0.2)
    assert result["loudness_lufs"] == pytest.approx(
        ai_config.loudness.narration_target_lufs, abs=1.0)
    # tracks are generated once and shared
    again = asyncio.run(mixer.mix(manifest, script, out))
    assert again["music_characters_paid"] == 0 and len(sound.calls) == 1


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------


def test_spoken_and_audio_plan_api(client, db_session, monkeypatch):
    case, v = _story(db_session)
    base = f"/api/cases/{case.id}/stories/{v.id}"
    assert client.post(base + "/spoken?language=en").status_code == 409
    assert client.post(base + "/audio-plan").status_code == 409
    assert client.get(base + "/audio-plan").status_code == 404

    _director(monkeypatch, [_no_contradiction(_good())])
    assert client.post(base + "/blueprint").status_code == 200
    gen = PlanGen([_good_plan()])
    monkeypatch.setattr("app.agents.audio_plan.get_generation_provider",
                        lambda: gen)
    r = client.post(base + "/audio-plan")
    assert r.status_code == 200, r.text
    plan_id = r.json()["id"]
    assert client.get(base + "/audio-plan").json()["id"] == plan_id

    monkeypatch.setattr("app.agents.spoken.get_generation_provider",
                        lambda: SpokenGen())
    r = client.post(base + "/spoken?language=en")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kind"] == "spoken" and body["spoken_checks"]["beats"] == 5
    # a spoken version shares its blueprint's audio plan
    sp = f"/api/cases/{case.id}/stories/{body['id']}"
    assert client.get(sp + "/audio-plan").json()["id"] == plan_id
    perf = client.get(sp + "/performance").json()
    assert perf["directed"] is True


class WordyGen(SpokenGen):
    """Tells every beat twice as long as the script; the reviewer, asked to tighten it, tells the beat at the script's own length."""

    double = True


def test_a_beat_told_much_longer_than_its_script_is_tightened_not_just_rejected(
        db_session, monkeypatch):
    gen = WordyGen()
    _, _, sv = _narrate(db_session, monkeypatch, gen)
    notes = json.loads(sv.critic_notes)
    assert notes["quality_gates"] == {"pass": True, "failures": []}
    assert notes["spoken"]["repair_iterations"] >= 1
    first = json.loads(next(u for r, _, u in gen.calls if r == "spoken_reviewer"))
    limit = first["beats"][0]["code_findings"]["too_long_tell_it_in_at_most_words"]
    assert limit < len(first["beats"][0]["text"].split())


def test_a_few_flagged_beats_do_not_fail_the_meaning_gate_but_a_larger_share_does(db_session, monkeypatch):
    monkeypatch.setattr(ai_config.spoken, "max_meaning_changed_share", 0.25)
    _, _, sv = _narrate(db_session, monkeypatch, SpokenGen(meaning_flags=("B03",)))        # 1 of 5 beats: within the share
    assert "meaning_changed" not in json.loads(sv.critic_notes)["quality_gates"]["failures"]
    monkeypatch.setattr(ai_config.spoken, "max_meaning_changed_share", 0.05)
    _, _, sv = _narrate(db_session, monkeypatch, SpokenGen(meaning_flags=("B03",)))        # the same beat is now too many
    assert "meaning_changed" in json.loads(sv.critic_notes)["quality_gates"]["failures"]


def test_a_beat_is_measured_against_its_source_in_the_same_language_speaking_rate(monkeypatch):
    monkeypatch.setattr("app.agents.spoken.get_generation_provider", lambda: SpokenGen())
    words = " ".join(["kelime"] * 40)
    length = SP.SpokenNarrator()._length("tr", words, words)      # Turkish is spoken slower than English: the same words are the same time
    assert length["too_long"] is False


def test_a_full_run_skips_the_cut_of_a_pilot_when_it_picks_its_spoken_version(db_session, monkeypatch):
    from app.documentary import jobs as J

    case, master, full = _narrate(db_session, monkeypatch, SpokenGen())
    pilot = asyncio.run(SP.SpokenNarrator().create(db_session, case, master, "en", beat_ids={"B01", "B02"}, pilot_seconds=30.0))
    assert json.loads(pilot.narrative_structure)["pilot_beat_ids"] == ["B01", "B02"]
    blueprint_id = json.loads(full.narrative_structure)["blueprint_id"]
    assert J.latest_spoken(db_session, master, "en", blueprint_id).id == pilot.id                           # a pilot is still the newest for a pilot
    assert J.latest_spoken(db_session, master, "en", blueprint_id, whole_film=True).id == full.id       # a full run narrates every beat


def test_a_mixed_beat_is_corrected_in_the_first_round_and_the_version_passes(db_session, monkeypatch):
    gen = SpokenGen(style_rounds=[{"B02": "mixed"}])
    _, _, sv = _narrate(db_session, monkeypatch, gen)
    notes = json.loads(sv.critic_notes)
    assert notes["quality_gates"] == {"pass": True, "failures": []}
    assert notes["spoken"]["review"]["corrected"] == {"B02": 1} and notes["spoken"]["per_beat"]["B02"]["verdict"] == "storyteller"


def test_a_correction_that_changes_too_much_is_not_taken_and_the_version_says_why(db_session, monkeypatch):
    class Rewrites(SpokenGen):
        def edit(self, text):
            return "A wholly different story that shares nothing at all with the beat it replaces, told in new words."

    _, _, sv = _narrate(db_session, monkeypatch, Rewrites())
    review = json.loads(sv.critic_notes)["spoken"]["review"]
    assert review["changed"] == [] and len(review["kept_original"]) == 5 and all("changed" in why for why in review["kept_original"].values())
    assert "wholly different" not in sv.story_text


def test_a_correction_that_breaks_a_fact_goes_back_to_the_text_before_it(db_session, monkeypatch):
    class BreaksAFact(SpokenGen):
        async def generate_structured(self, role, system, user, **extra):
            data, res = await super().generate_structured(role, system, user, **extra)
            texts = {b["beat_id"]: b["text"] for b in json.loads(user)["beats"]}
            data["beats"] = [{"beat_id": r["beat_id"], "ok": False, "verdict": "mixed", "problems": [{"type": "fact_changed", "quote": "the correction changed a date"}]}
                             if texts[r["beat_id"]].endswith("That part is fixed now.") else r for r in data["beats"]]
            return data, res

    _, _, sv = _narrate(db_session, monkeypatch, BreaksAFact(style_rounds=[{"B02": "mixed"}]))
    spoken = json.loads(sv.critic_notes)["spoken"]
    assert spoken["review"]["reverted"] == {"B02": "failed the fact check after the correction"}
    assert "That part is fixed now." not in sv.story_text and spoken["per_beat"]["B02"]["verdict"] == "mixed"


def test_a_beat_is_never_corrected_more_often_than_the_limit_and_the_rounds_stay_under_the_cap(db_session, monkeypatch):
    gen = SpokenGen(style_rounds=[{"B03": "newsreader"}] * 10)
    _, _, sv = _narrate(db_session, monkeypatch, gen)
    spoken = json.loads(sv.critic_notes)["spoken"]
    assert spoken["review"]["corrected"]["B03"] <= ai_config.spoken.max_repairs_per_beat
    assert spoken["repair_iterations"] <= ai_config.spoken.max_repair_iterations


def test_the_last_round_is_verified_by_one_more_call_that_corrects_nothing_only_when_the_switch_is_on(db_session, monkeypatch):
    monkeypatch.setattr(ai_config.spoken, "review_verify", True)
    gen = SpokenGen(style_rounds=[{"B03": "newsreader"}] * 10)
    _narrate(db_session, monkeypatch, gen, repair_rounds=0)             # one round of corrections, then the verifying call
    reviews = [json.loads(u) for r, _, u in gen.calls if r == "spoken_reviewer"]
    assert [mode_of(sy) for r, sy, _ in gen.calls if r == "spoken_reviewer"] == ["review", "verify"] and [b["beat_id"] for b in reviews[1]["beats"]] == ["B03"]


def test_every_reviewer_call_of_a_case_and_language_starts_with_the_same_prefix_and_the_writers_calls_share_theirs(db_session, monkeypatch):
    monkeypatch.setattr(ai_config.spoken, "write_beats_per_call", 1)
    gen = SpokenGen(style_rounds=[{"B02": "mixed"}])
    _narrate(db_session, monkeypatch, gen)
    reviews = [(p, k) for r, p, k in gen.extras if r == "spoken_reviewer"]
    writes = [(p, k) for r, p, k in gen.extras if r == "spoken_writer"]
    assert len(reviews) == 2 and len(writes) == 5
    assert len({p for p, _ in reviews}) == 1 and len({k for _, k in reviews}) == 1 and reviews[0][0] and "SOURCE BEATS" in reviews[0][0]
    assert len({p for p, _ in writes}) == 1 and len({k for _, k in writes}) == 1 and writes[0][0].strip().startswith("You are one of the best true-crime storytellers")
    assert reviews[0][1] != writes[0][1]
    assert all("That part is fixed now." not in p and "walked to the old house" not in p for p, _ in reviews + writes)          # nothing a round changes is in the shared start


def test_the_reviewer_is_asked_for_at_most_the_configured_number_of_problems():
    from app.documentary.native import reviewer_task

    assert f"at most {ai_config.spoken.max_style_problems}," in reviewer_task("en", "review")


def test_a_story_saved_as_one_section_gives_beats_without_the_act_markers():
    """The act markers of a one-section story are paragraphs of their own that the blueprint counts. Left in a beat's text they made the
    writer answer with the wrong ids, and the whole chunk was told again beat by beat (more than half of all chunks)."""
    from app.documentary.spoken import beat_sections

    text = "[[ACT:act1]]\n\nFirst paragraph.\n\nSecond paragraph.\n\n[[ACT:act2]]\n\nThird paragraph."
    blueprint = {"beats": [{"id": "B01", "act_id": "full", "paragraphs": [1, 2]},
                           {"id": "B02", "act_id": "full", "paragraphs": [3, 5]}]}
    beats = beat_sections([{"id": "full", "text": text}], blueprint)
    assert [b["text"] for b in beats] == ["First paragraph.", "Second paragraph.\n\nThird paragraph."]
    assert not any("[[ACT" in b["text"] for b in beats)


def test_the_writer_makes_one_call_per_beat_in_its_first_pass_and_the_review_is_one_call(db_session, monkeypatch):
    monkeypatch.setattr(ai_config.spoken, "write_beats_per_call", 1)
    gen = SpokenGen()
    _, _, sv = _narrate(db_session, monkeypatch, gen)
    writes = [json.loads(u) for r, _, u in gen.calls if r == "spoken_writer"]
    assert len(writes) == 5 and all(w["script"].count("[[ACT:B") == 1 for w in writes)      # five beats, five calls, one beat each
    assert len([1 for r, _, _ in gen.calls if r == "spoken_reviewer"]) == 1                  # one call for all five beats, not one per beat or per check
    assert sv.kind == "spoken"


def test_by_default_one_reviewer_call_checks_the_whole_text_and_a_clean_text_is_written_once(db_session, monkeypatch):
    gen = SpokenGen()
    case, v = _with_blueprint(db_session, monkeypatch)
    monkeypatch.setattr("app.agents.spoken.get_generation_provider", lambda: gen)
    sv = asyncio.run(SP.SpokenNarrator().create(db_session, case, v, "en"))
    assert [r for r, _, _ in gen.calls] == ["spoken_writer", "spoken_reviewer"]            # one write of five beats, one review: facts, voice, grammar, back-translation together
    notes = json.loads(sv.critic_notes)
    assert notes["quality_gates"] == {"pass": True, "failures": []} and notes["spoken"]["repair_iterations"] == 0
    assert sv.native_quality_score == 100.0 and sv.semantic_consistency_score == 100.0


@pytest.mark.parametrize("verify", [False, True])
def test_a_beat_with_an_addition_is_corrected_in_the_one_pass_and_read_again_alone_only_with_the_verify_switch(db_session, monkeypatch, verify):
    monkeypatch.setattr(ai_config.spoken, "review_verify", verify)
    class AddsAFrame(SpokenGen):
        async def generate_text(self, role, system, user, **extra):
            res = await super().generate_text(role, system, user, **extra)
            res.text = res.text.replace("[[ACT:B03]]\n\n", "[[ACT:B03]]\n\nBut the court was told that it began. ")      # the first telling of B03 adds a legal frame the script does not have
            return res

    gen = AddsAFrame(additions={"B03": "But the court was told that it began."})
    case, v = _with_blueprint(db_session, monkeypatch)
    monkeypatch.setattr("app.agents.spoken.get_generation_provider", lambda: gen)
    sv = asyncio.run(SP.SpokenNarrator().create(db_session, case, v, "en"))
    reviews = [json.loads(u) for r, _, u in gen.calls if r == "spoken_reviewer"]
    assert [[b["beat_id"] for b in r["beats"]] for r in reviews] == [["B01", "B02", "B03", "B04", "B05"]] + ([["B03"]] if verify else [])
    assert "court was told" not in sv.story_text
    notes = json.loads(sv.critic_notes)["spoken"]
    assert notes["review"]["corrected"] == {"B03": 1} and notes["repair_iterations"] == (1 if verify else 0)
    assert notes["review"]["unverified_fixes"] == ([] if verify else ["B03"]) and notes["per_beat"]["B03"]["meaning_ok"] is True
    assert [problem["type"] for problem in notes["per_beat"]["B03"]["problems"]] in (["fact_added"], [])


def test_a_beat_that_loses_names_of_its_source_does_not_pass_the_fact_check():
    from app.agents.spoken import SpokenNarrator

    src = {"B01": "At midnight Navjeet Singh left Ormond. He met Sharwan on North Road."}
    kept = {"id": "B01", "text": "At midnight Navjeet left Ormond. He met Sharwan on North Road."}
    lost = {"id": "B01", "text": "At midnight he left. He met him on the road."}
    checker = SpokenNarrator.__new__(SpokenNarrator)
    checker.cfg = ai_config.spoken
    clean = {"verdict": "storyteller", "back_translation": "", "facts": {"missing": [], "added": [], "changed": [], "certainty": []}, "problems": []}
    assert checker._check_of("en", src["B01"], kept["text"], clean)["meaning_ok"] is True            # one of six names left out (Singh): within the share
    result = checker._check_of("en", src["B01"], lost["text"], clean)
    assert result["meaning_ok"] is False and {"navjeet", "singh", "ormond", "sharwan", "north", "road"} >= set(result["meaning"]["missing"])
    assert "navjeet" in result["meaning"]["missing"]
    assert checker._check_of("en", src["B01"], kept["text"], {"unchecked": True})["meaning_ok"] is False          # a beat the reviewer did not return is not assumed fine


def test_names_are_compared_without_accents_case_or_a_suffix_after_an_apostrophe():
    from app.documentary.spoken import missing_anchors, named_anchors

    assert named_anchors("Then Martin met Zoë near Köln. Later Ayşe left.") == ["martin", "zoe", "koln", "ayse"]
    assert missing_anchors("Then Martin met Zoë in Köln.", "Martin'in Zoe ile Koln'de karşılaşması.", "tr") == ([], 3)
    assert missing_anchors("Then Martin met Zoë.", "Then he met her.", "en") == (["martin", "zoe"], 2)
    assert missing_anchors("Dann traf Martin Zoë.", "Dann traf er sie.", "de") == ([], 0)     # German is not checked: it capitalizes every noun


def test_the_documentary_overview_reports_the_spoken_version_of_every_language_not_only_of_the_master(db_session, client, monkeypatch):
    """Each language has its own final text, blueprint and spoken version; the Language Versions tab showed "not generated" for every
    language but the one of the master story."""
    from datetime import UTC, datetime

    from app.db.models import StoryVersion
    from app.documentary.blueprint import NarrativeDirector

    case, en_final, en_spoken = _narrate(db_session, monkeypatch, SpokenGen())
    de_final = StoryVersion(
        case_id=case.id, version=2, kind="final", language="de", narrative_angle="{}", narrative_structure=en_final.narrative_structure,
        story_text=en_final.story_text, text_hash="h-de", engagement_score=80.0, status="ready", approved_by="test",
        approved_at=datetime(2026, 1, 1, tzinfo=UTC))
    db_session.add(de_final)
    db_session.commit()
    _director(monkeypatch, [_no_contradiction(_good())])
    asyncio.run(NarrativeDirector().create(db_session, case, de_final))
    monkeypatch.setattr("app.agents.spoken.get_generation_provider", lambda: SpokenGen())
    de_spoken = asyncio.run(SP.SpokenNarrator().create(db_session, case, de_final, "de"))

    languages = client.get(f"/api/cases/{case.id}/documentary").json()["languages"]
    assert languages["en"]["version_id"] == en_spoken.id
    assert languages["de"]["version_id"] == de_spoken.id


def test_the_reviewer_has_a_large_token_limit_so_its_corrected_beats_are_never_cut_off():
    assert ai_config.generation_for("spoken_reviewer").max_tokens >= 32000
    assert ai_config.model_for("spoken_reviewer") != ai_config.model_for("spoken_writer")
