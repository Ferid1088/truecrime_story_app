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


def test_spoken_critics_never_judge_with_the_writer_model():
    writer = ai_config.model_for("spoken_writer")
    critics = {ai_config.model_for(r)
               for r in ("spoken_meaning_checker", "spoken_style_critic")}
    assert writer not in critics
    for role in ("spoken_meaning_checker", "spoken_style_critic"):
        assert writer not in ai_config.fallback_models_for(role)
    # strict group: the writer never falls back to a critic's model either
    assert not critics & set(ai_config.fallback_models_for("spoken_writer"))


def test_group_reviewer_on_its_author_model_is_a_config_error():
    raw = _raw()
    _routing(raw)["spoken_style_critic"] = _routing(raw)["spoken_writer"]
    with pytest.raises(Exception, match="also writes"):
        AIConfig.model_validate(raw)


def test_groups_are_independent_of_each_other():
    raw = _raw()
    # A story reviewer may share the spoken writer's model: it never
    # judges spoken text.
    # (the spoken critics are moved to the other model so that the spoken
    # group itself stays independent)
    _routing(raw)["spoken_writer"] = _routing(raw)["grounding_validator"]
    for role in ("spoken_meaning_checker", "spoken_style_critic", "spoken_addition_inspector"):
        _routing(raw)[role] = "premium"
    cfg = AIConfig.model_validate(raw)
    assert cfg.model_for("spoken_writer") == cfg.model_for("grounding_validator")


@pytest.mark.parametrize("mutate, match", [
    (lambda ri: ri["groups"][0]["reviewers"].append("no_such_role"), "unknown roles"),
    (lambda ri: ri["groups"][0]["authors"].append("spoken_style_critic"),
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
    assert "خونواده" in SP.critic_system_prompt("fa")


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
    """Writer: tells each beat; can open with a comment to the 'user' once.
    Meaning check: always fine. Style critic: verdicts from a script
    (per call), default storyteller."""

    def __init__(self, style_rounds=(), lead_in=False, short=False, meaning_flags=(), additions=None):
        self.meaning_flags = set(meaning_flags)
        self.additions = dict(additions or {})          # beat id -> what the retelling "adds"; the small inspector flags it until the beat is rewritten
        self.style_rounds = list(style_rounds)
        self.lead_in = lead_in
        self.short = short
        self.calls: list[tuple[str, str, str]] = []

    def is_configured(self):
        return True

    def proofread(self, text: str) -> str:
        """The cheap proofreader of the fake: a text with nothing wrong comes back as it is."""
        return text

    @staticmethod
    def _payload(user: str) -> dict:
        return json.loads(user.split("INPUT:\n", 1)[1] if "INPUT:\n" in user else user)

    async def generate_text(self, role, system, user):
        self.calls.append((role, system, user))
        payload = self._payload(user)
        if role == "spoken_grammar_fixer":
            return GenerationResult(text=self.proofread(payload["text"]), model="m/grammar", provider="fake")
        if "beats" in payload:  # repair
            pairs = [(b["beat_id"], _told(b["source"], "That part is fixed now."))
                     for b in payload["beats"]]
        else:
            pairs = [(s["id"], _told(s["text"]))
                     for s in _parse_sections(payload["script"])]
        if self.short:
            pairs = [(i, " ".join(t.split()[: len(t.split()) // 2]) + ".") for i, t in pairs]
        text = "\n\n".join(f"[[ACT:{i}]]\n\n{t}" for i, t in pairs)
        if self.lead_in:
            self.lead_in = False
            text = f"Sure! Here is the narration.\n\n{text}\n\n---\n\n**Changes**\n- all"
        return GenerationResult(text=text, model="m/spoken-writer", provider="fake")

    async def generate_structured(self, role, system, user):
        self.calls.append((role, system, user))
        payload = json.loads(user)
        if role == "spoken_addition_inspector":
            flagged = [{"beat_id": b["beat_id"], "added": [self.additions[b["beat_id"]]]}
                       for b in payload["beats"] if b["beat_id"] in self.additions and self.additions[b["beat_id"]] in b["spoken"]]
            return {"beats": flagged}, GenerationResult(text="{}", model=f"m/{role}", provider="fake")
        if role == "spoken_meaning_checker":
            data = {"beats": [{"beat_id": b["beat_id"], "missing": [], "added": [],
                               "changed": ["a relative"] if b["beat_id"] in self.meaning_flags else [], "certainty": []}
                              for b in payload["beats"]]}
        else:
            ids = [s["id"] for s in _parse_sections(payload["narration"])]
            verdicts = self.style_rounds.pop(0) if self.style_rounds else {}
            beats = []
            for i in ids:
                v = verdicts.get(i, "storyteller")
                problems = [] if v == "storyteller" else [
                    {"quote": "walked", "why": "stiff", "suggestion": "went"}]
                beats.append({"beat_id": i, "verdict": v, "problems": problems})
            worst = ("newsreader" if "newsreader" in verdicts.values() else
                     "mixed" if verdicts else "storyteller")
            data = {"overall": worst, "beats": beats, "notes": "ok"}
        return data, GenerationResult(text="{}", model=f"m/{role}", provider="fake")


def _with_blueprint(db, monkeypatch):
    case, v = _story(db)
    _director(monkeypatch, [_no_contradiction(_good())])
    from app.documentary.blueprint import NarrativeDirector
    asyncio.run(NarrativeDirector().create(db, case, v))
    return case, v


def _narrate(db, monkeypatch, gen, language="en", case_v=None, repair_rounds=3):
    """The repair rounds are off in the shipped config (each text is written once); these tests of the repair itself switch them on."""
    monkeypatch.setattr(ai_config.spoken, "max_repair_iterations", repair_rounds)
    monkeypatch.setattr(ai_config.spoken, "llm_checks", True)      # shipped off; the tests of the inspectors switch them on
    case, v = case_v or _with_blueprint(db, monkeypatch)
    monkeypatch.setattr("app.agents.spoken.get_generation_provider", lambda: gen)
    return case, v, asyncio.run(SP.SpokenNarrator().create(db, case, v, language))


class FailsOnce(SpokenGen):
    """The provider stops (like a 503) on the n-th model call, once."""

    def __init__(self, fail_at: int):
        super().__init__()
        self.fail_at, self.seen = fail_at, 0

    async def _maybe_fail(self):
        self.seen += 1
        if self.seen == self.fail_at:
            raise RuntimeError("503 overloaded")

    async def generate_text(self, role, system, user):
        await self._maybe_fail()
        return await super().generate_text(role, system, user)

    async def generate_structured(self, role, system, user):
        await self._maybe_fail()
        return await super().generate_structured(role, system, user)


def test_a_run_that_stops_on_a_provider_error_continues_without_paying_again(db_session, monkeypatch, tmp_path):
    monkeypatch.setattr(ai_config.spoken, "llm_checks", True)
    case, v = _with_blueprint(db_session, monkeypatch)
    first = FailsOnce(fail_at=3)
    monkeypatch.setattr("app.agents.spoken.get_generation_provider", lambda: first)
    with pytest.raises(RuntimeError, match="503"):
        asyncio.run(SP.SpokenNarrator(resume_dir=tmp_path).create(db_session, case, v, "en"))
    kept = len(list(tmp_path.glob("*.json")))
    assert kept == 2, "the two answers before the failure are kept"
    second = SpokenGen()
    monkeypatch.setattr("app.agents.spoken.get_generation_provider", lambda: second)
    sv = asyncio.run(SP.SpokenNarrator(resume_dir=tmp_path).create(db_session, case, v, "en"))
    assert sv.kind == "spoken"
    plain = SpokenGen()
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
    # two of five beats are mixed: 60 percent storyteller is under the 70 the version needs, so the mixed beats are repaired and re-checked
    assert spoken["repair_iterations"] == 1
    assert spoken["per_beat"]["B02"]["verdict"] == "storyteller"
    assert "That part is fixed now." in stored_sections(sv)[1]["text"]
    writer_msgs = [u for r, _, u in gen.calls if r == "spoken_writer"]
    assert all(u.startswith("TASK:") for u in writer_msgs)
    repair = json.loads(writer_msgs[-1].split("INPUT:\n", 1)[1])
    assert [b["beat_id"] for b in repair["beats"]] == ["B02", "B03"]
    assert repair["beats"][0]["style_problems"][0]["suggestion"] == "went"
    assert sv.native_quality_score == 100.0
    struct = json.loads(sv.narrative_structure)
    assert struct["blueprint_id"] == latest_blueprint(db_session, master.id).id


@pytest.mark.parametrize("language", ["fa", "ar"])
def test_the_story_meaning_check_covers_every_beat_in_fa_and_ar(db_session, monkeypatch, language):
    """Part A6(5): the fact check of the narration runs for the Persian and the Arabic version on
    all beats, in the language's own text (the host's meaning check is a separate prompt)."""
    gen = SpokenGen()
    _, _, sv = _narrate(db_session, monkeypatch, gen, language)
    checks = [json.loads(u) for r, _, u in gen.calls if r == "spoken_meaning_checker"]
    seen = {b["beat_id"] for c in checks for b in c["beats"]}
    assert seen == {"B01", "B02", "B03", "B04", "B05"}
    assert all(c["spoken_language"] == language for c in checks)
    assert json.loads(sv.critic_notes)["spoken"]["per_beat"]["B05"]["meaning_ok"] is True


def test_newsreader_tone_fails_the_gates(db_session, monkeypatch):
    stubborn = {"B03": "newsreader", "B04": "newsreader"}
    gen = SpokenGen(style_rounds=[stubborn] * 10)
    _, _, sv = _narrate(db_session, monkeypatch, gen)
    gates = json.loads(sv.critic_notes)["quality_gates"]
    assert not gates["pass"]
    assert {"newsreader_tone", "not_enough_storytelling"} <= set(gates["failures"])
    spoken = json.loads(sv.critic_notes)["spoken"]
    # a beat is sent back at most max_repairs_per_beat times, also when the writer answers with the same words; then the gates judge it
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
    """Tells every beat twice as long as the script; a repair that is asked to tighten it
    tells the beat at the script's own length."""

    async def generate_text(self, role, system, user):
        self.calls.append((role, system, user))
        payload = self._payload(user)
        if role == "spoken_grammar_fixer":
            return GenerationResult(text=payload["text"], model="m/grammar", provider="fake")
        if "beats" in payload:
            pairs = [(b["beat_id"], _told(b["source"]) if b.get("too_long_for_the_length")
                      else _told(b["current"])) for b in payload["beats"]]
        else:
            pairs = [(s["id"], _told(s["text"]) + "\n\n" + _told(s["text"]))
                     for s in _parse_sections(payload["script"])]
        text = "\n\n".join(f"[[ACT:{i}]]\n\n{t}" for i, t in pairs)
        return GenerationResult(text=text, model="m/spoken-writer", provider="fake")


def test_a_beat_told_much_longer_than_its_script_is_tightened_not_just_rejected(
        db_session, monkeypatch):
    gen = WordyGen()
    _, _, sv = _narrate(db_session, monkeypatch, gen)
    notes = json.loads(sv.critic_notes)
    assert notes["quality_gates"] == {"pass": True, "failures": []}
    assert notes["spoken"]["repair_iterations"] >= 1
    repair = [json.loads(u.split("INPUT:\n", 1)[1]) for r, _, u in gen.calls
              if r == "spoken_writer" and "INPUT:\n" in u and "output_template" in u]
    problem = repair[0]["beats"][0]["too_long_for_the_length"]
    assert problem["max_words"] < problem["spoken_words"] and problem["source_words"] > 0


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


def test_a_mixed_beat_is_left_alone_while_the_version_passes_the_storytelling_gate(db_session, monkeypatch):
    gen = SpokenGen(style_rounds=[{"B02": "mixed"}])
    _, _, sv = _narrate(db_session, monkeypatch, gen)
    notes = json.loads(sv.critic_notes)
    assert notes["quality_gates"] == {"pass": True, "failures": []}      # 4 of 5 beats are storyteller: 80 percent, the gate asks 70
    assert notes["spoken"]["repair_iterations"] == 0
    assert notes["spoken"]["per_beat"]["B02"]["verdict"] == "mixed"
    assert not [u for r, _, u in gen.calls if r == "spoken_writer" and "output_template" in u]


def test_a_beat_is_never_rewritten_more_often_than_the_limit_and_the_rounds_stay_under_the_cap(db_session, monkeypatch):
    gen = SpokenGen(style_rounds=[{"B03": "newsreader"}] * 10)
    _, _, sv = _narrate(db_session, monkeypatch, gen)
    spoken = json.loads(sv.critic_notes)["spoken"]
    repairs = [u for r, _, u in gen.calls if r == "spoken_writer" and "output_template" in u]
    assert len(repairs) <= ai_config.spoken.max_repairs_per_beat
    assert spoken["repair_iterations"] <= ai_config.spoken.max_repair_iterations


def test_after_a_fact_repair_the_meaning_is_checked_again_but_the_style_critic_only_for_beats_that_sounded_wrong(db_session, monkeypatch):
    gen = SpokenGen(meaning_flags={"B02"})
    _, _, sv = _narrate(db_session, monkeypatch, gen)
    first = len([1 for r, _, _ in gen.calls if r == "spoken_style_critic"])
    meanings = [json.loads(u) for r, _, u in gen.calls if r == "spoken_meaning_checker"]
    assert [b["beat_id"] for b in meanings[-1]["beats"]] == ["B02"]      # the rewritten beat was fact-checked again
    assert first == 1, "the style critic ran once, on the first pass: B02 was rewritten for its facts and sounded right"


def test_the_style_critic_is_asked_for_at_most_the_configured_number_of_problems():
    from app.documentary.spoken import critic_system_prompt

    assert f"at most {ai_config.spoken.max_style_problems}, the worst first" in critic_system_prompt("en")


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


def test_the_writer_makes_one_call_per_beat_in_its_first_pass_and_the_checks_stay_in_chunks(db_session, monkeypatch):
    monkeypatch.setattr(ai_config.spoken, "write_beats_per_call", 1)
    gen = SpokenGen()
    _, _, sv = _narrate(db_session, monkeypatch, gen)
    writes = [json.loads(u.split("INPUT:\n", 1)[1]) for r, _, u in gen.calls if r == "spoken_writer"]
    assert len(writes) == 5 and all(w["script"].count("[[ACT:B") == 1 for w in writes)      # five beats, five calls, one beat each
    assert len([1 for r, _, _ in gen.calls if r == "spoken_meaning_checker"]) == 1          # one chunk of beats, not one call per beat
    assert sv.kind == "spoken"


def test_by_default_only_the_small_inspector_looks_at_the_spoken_text_and_a_clean_text_is_written_once(db_session, monkeypatch):
    gen = SpokenGen(style_rounds=[{"B04": "newsreader"}] * 10, meaning_flags={"B02"})      # what the two big inspectors would say is never asked for
    case, v = _with_blueprint(db_session, monkeypatch)
    monkeypatch.setattr("app.agents.spoken.get_generation_provider", lambda: gen)
    sv = asyncio.run(SP.SpokenNarrator().create(db_session, case, v, "en"))
    roles = [r for r, _, _ in gen.calls]
    assert "spoken_meaning_checker" not in roles and "spoken_style_critic" not in roles
    assert roles.count("spoken_writer") == 1 and roles.count("spoken_addition_inspector") == 1     # one chunk of five beats: one write, one cheap inspection
    notes = json.loads(sv.critic_notes)
    assert notes["quality_gates"] == {"pass": True, "failures": []} and notes["spoken"]["repair_iterations"] == 0
    assert sv.native_quality_score is None and sv.semantic_consistency_score is None


def test_a_beat_the_small_inspector_flags_goes_back_to_the_writer_with_the_quoted_addition_and_only_that_beat_is_written_again(db_session, monkeypatch):
    class AddsAFrame(SpokenGen):
        async def generate_text(self, role, system, user):
            res = await super().generate_text(role, system, user)
            if "output_template" not in user:                       # the first telling of B03 adds a legal frame the script does not have
                res.text = res.text.replace("[[ACT:B03]]\n\n", "[[ACT:B03]]\n\nBut the court was told that it began. ")
            return res

    gen = AddsAFrame(additions={"B03": "But the court was told that it began."})
    case, v = _with_blueprint(db_session, monkeypatch)
    monkeypatch.setattr("app.agents.spoken.get_generation_provider", lambda: gen)
    sv = asyncio.run(SP.SpokenNarrator().create(db_session, case, v, "en"))
    repairs = [json.loads(u.split("INPUT:\n", 1)[1]) for r, _, u in gen.calls if r == "spoken_writer" and "output_template" in u]
    assert [[b["beat_id"] for b in r["beats"]] for r in repairs] == [["B03"]]                          # only the flagged beat
    assert repairs[0]["beats"][0]["fact_problems"]["added"] == ["But the court was told that it began."]
    inspections = [json.loads(u)["beats"] for r, _, u in gen.calls if r == "spoken_addition_inspector"]
    assert [b["beat_id"] for b in inspections[-1]] == ["B03"]                                        # the repaired beat is inspected again, nothing else
    assert "court was told" not in sv.story_text
    assert json.loads(sv.critic_notes)["spoken"]["repair_iterations"] == 1


def test_a_beat_that_loses_names_of_its_source_is_not_backed():
    from app.agents.spoken import SpokenNarrator

    src = {"B01": "At midnight Navjeet Singh left Ormond. He met Sharwan on North Road."}
    kept = {"id": "B01", "text": "At midnight Navjeet left Ormond. He met Sharwan on North Road."}
    lost = {"id": "B01", "text": "At midnight he left. He met him on the road."}
    checker = SpokenNarrator.__new__(SpokenNarrator)
    checker.cfg = ai_config.spoken
    assert checker._backed("en", src, [kept])["B01"]["meaning_ok"] is True            # one of six names left out (Singh): within the share
    result = checker._backed("en", src, [lost])["B01"]
    assert result["meaning_ok"] is False and {"navjeet", "singh", "ormond", "sharwan", "north", "road"} >= set(result["meaning"]["missing"])
    assert "navjeet" in result["meaning"]["missing"] and result["verdict"] == "unrated"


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


def test_the_small_inspector_has_no_token_limit_so_its_answer_is_never_cut_off():
    assert ai_config.generation_for("spoken_addition_inspector").max_tokens is None
    assert ai_config.generation_for("spoken_writer").max_tokens is not None            # the other roles keep their limit
    assert ai_config.model_for("spoken_addition_inspector") != ai_config.model_for("spoken_writer")
