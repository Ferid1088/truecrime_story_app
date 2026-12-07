"""The two steps of the production: the dry takes for the owner's review (nothing is mixed), then the mix only with his approval and only with the takes he heard."""

import asyncio
import json

import pytest
from audiodrama_support import FIXTURE, SAMPLE_PLAN, FakeGen, FakeSounds, FakeVoices

from app.audiodrama import media
from app.audiodrama.agents import InteractionDirector
from app.audiodrama.parser import ScriptParser
from app.audiodrama.production import ApprovalRequired, DramaProduction
from app.audiodrama.studio import SoundStudio, TakeStudio
from app.core.ai_config import ai_config

BILL = "pqHfZKP75CvOlQylNhV4"


def script():
    return ScriptParser().parse(FIXTURE.read_text(encoding="utf-8"))


def production(tmp_path, voices=None, sounds=None, gen=None):
    director = InteractionDirector(gen=gen or FakeGen(plan=SAMPLE_PLAN))
    return DramaProduction(tmp_path, TakeStudio(tmp_path, voices or FakeVoices()), SoundStudio(tmp_path, sounds or FakeSounds()), director)


def test_the_dry_takes_are_numbered_files_with_an_index_and_nothing_is_mixed_or_directed(tmp_path):
    sounds, gen, voices = FakeSounds(), FakeGen(plan=SAMPLE_PLAN), FakeVoices()
    p = production(tmp_path, voices, sounds, gen)
    dry = asyncio.run(p.prepare(script(), tmp_path / "out.review"))
    assert [f.name for f in dry.files] == ["001_L001_Bill.mp3", "002_L002_Bill.mp3", "003_L003_George.mp3", "004_L004_Rachel.mp3", "005_L005_Bill.mp3"]
    rows = dry.index.read_text(encoding="utf-8").splitlines()
    assert len(rows) == 5 and rows[3].startswith("004 | L004 | اپراتور (Rachel)") and "دست بهش زدید" in rows[3]
    assert sounds.prompts == [] and gen.calls == [] and not (tmp_path / "out.mp3").exists()      # no sound made, no director, no mix
    assert all(f.stat().st_size > 1000 for f in dry.files) and len(voices.requests) == 5


def test_the_narrator_is_voiced_by_the_configured_narrator_unless_the_drama_names_its_own(tmp_path):
    assert ai_config.audiodrama_settings().narrator_voice_id == BILL
    voices = FakeVoices()
    asyncio.run(production(tmp_path, voices).prepare(script(), tmp_path / "a.review"))
    assert {r.voice_id for r in voices.requests if r.text.startswith("دوم")} == {BILL}
    other = FakeVoices()
    p = DramaProduction(tmp_path / "w", TakeStudio(tmp_path / "w", other), SoundStudio(tmp_path / "w", FakeSounds()), narrator_voice_id="x" * 20)
    asyncio.run(p.prepare(script(), tmp_path / "b.review"))
    assert {r.voice_id for r in other.requests if r.text.startswith("دوم")} == {"x" * 20}


def test_the_dry_phase_voices_a_line_again_that_lost_its_words(tmp_path):
    seed = ai_config.audiodrama_settings().seed
    voices = FakeVoices(lose_words_for_seed=seed)
    dry = asyncio.run(production(tmp_path, voices).prepare(script(), tmp_path / "out.review"))
    assert max(r.seed for r in voices.requests) == seed + 1 and dry.findings == []
    manifest = json.loads((tmp_path / "out.review" / "manifest.json").read_text())
    assert set(manifest["attempts"].values()) == {1}


def test_the_mix_is_refused_without_approval_and_without_reviewed_takes(tmp_path):
    p = production(tmp_path)
    with pytest.raises(ApprovalRequired, match="not approved"):
        asyncio.run(p.render(script(), tmp_path / "out.mp3", tmp_path / "out.review", approved=False))
    with pytest.raises(ApprovalRequired, match="no reviewed takes"):
        asyncio.run(p.render(script(), tmp_path / "out.mp3", tmp_path / "out.review", approved=True))
    assert not (tmp_path / "out.mp3").exists()


def test_with_the_approval_the_mix_uses_exactly_the_reviewed_takes_and_makes_an_mp3(tmp_path):
    voices, sounds = FakeVoices(), FakeSounds()
    p = production(tmp_path, voices, sounds)
    asyncio.run(p.prepare(script(), tmp_path / "out.review"))
    paid, requests = p._voices.paid_characters, len(voices.requests)
    result = asyncio.run(p.render(script(), tmp_path / "out.mp3", tmp_path / "out.review", approved=True, plan_file=tmp_path / "out.plan.json"))
    assert len(voices.requests) == requests and p._voices.paid_characters == paid          # nothing was voiced again
    assert (tmp_path / "out.mp3").stat().st_size > 5000 and len(media.decode(tmp_path / "out.mp3", 44100)) / 44100 == pytest.approx(result.seconds, abs=0.6)
    assert {s[0] for s in sounds.prompts} == {"a sparse slow piano, cold", "soft wind over grass", ai_config.audiodrama_settings().space.spaces["small_room"].bed_prompt}          # the plan's sounds and the room tone of the default space
    report = json.loads((tmp_path / "out.json").read_text())
    assert any(p_["type"] == "hard_interruption" for p_ in report["placements"]) and (tmp_path / "out.plan.json").exists()


def test_the_directors_plan_is_kept_and_reused_so_a_second_mix_asks_the_model_nothing(tmp_path):
    gen = FakeGen(plan=SAMPLE_PLAN)
    p = production(tmp_path, gen=gen)
    asyncio.run(p.prepare(script(), tmp_path / "out.review"))
    for _ in range(2):
        asyncio.run(p.render(script(), tmp_path / "out.mp3", tmp_path / "out.review", approved=True, plan_file=tmp_path / "out.plan.json"))
    assert len(gen.calls) == 1


def test_a_take_that_changed_after_the_review_stops_the_mix(tmp_path):
    p = production(tmp_path)
    asyncio.run(p.prepare(script(), tmp_path / "out.review"))
    changed = FIXTURE.read_text(encoding="utf-8").replace("آروم باشید آقا", "صبر کنید آقا")
    with pytest.raises(ApprovalRequired, match="L004"):
        asyncio.run(p.render(ScriptParser().parse(changed), tmp_path / "out.mp3", tmp_path / "out.review", approved=True,
                             plan_file=tmp_path / "out.plan.json"))
    assert not (tmp_path / "out.mp3").exists()


def test_a_script_naming_only_the_voice_is_read_and_the_director_adds_the_cues_it_lacks(tmp_path):
    text = "Erzaehler (Bill):\nیه صبح بود.\n\nHund (George):\nبیا بریم—\n\nNotruf (Rachel):\nآروم باشید.\n"
    plan = {"interactions": [{"line_id": "L003", "type": "hard_interruption", "reason": "she cuts in"}],
            "cues": [{"after_line": None, "kind": "music", "prompt": "a quiet piano", "seconds": 8, "role": "bed", "until": "script_end", "gain_db": -16, "duck_db": 8},
                     {"after_line": "L001", "kind": "silence", "seconds": 1.0}]}
    parsed = ScriptParser().parse(text)
    assert parsed.characters["Erzaehler"].is_narrator and parsed.characters["Hund"].voice_id == "JBFqnCBsd6RMkjVDRZzb"
    assert [ln.id for ln in parsed.lines() if ln.unfinished] == ["L002"]
    sounds = FakeSounds()
    p = production(tmp_path, voices=FakeVoices(), sounds=sounds, gen=FakeGen(plan=plan))
    asyncio.run(p.prepare(parsed, tmp_path / "r.review"))
    result = asyncio.run(p.render(parsed, tmp_path / "r.mp3", tmp_path / "r.review", approved=True, plan_file=tmp_path / "r.plan.json"))
    assert [c.kind for c in parsed.cues()] == ["music", "silence"] and ("a quiet piano", 8.0, True) in sounds.prompts
    assert result.timeline.silences and [b for b in result.timeline.beds if b.kind != "room"][0].end == pytest.approx(result.timeline.total)


def test_a_line_that_stays_faulty_after_all_rounds_still_leaves_a_manifest_that_matches_its_takes(tmp_path, monkeypatch):
    from app.audiodrama.models import Finding
    from app.audiodrama.qa import QualityChecker
    monkeypatch.setattr(QualityChecker, "takes", lambda self, s, takes: [Finding("pace", "L002", "always slow", "retake")])
    p = production(tmp_path)
    s = script()
    asyncio.run(p.prepare(s, tmp_path / "out.review"))
    manifest = json.loads((tmp_path / "out.review" / "manifest.json").read_text(encoding="utf-8"))
    again = asyncio.run(p.voice_all(s, manifest["attempts"]))
    assert {lid: p._fingerprint(t) for lid, t in again.items()} == manifest["takes"] and manifest["attempts"]["L002"] == ai_config.audiodrama_settings().checks.max_fix_rounds


def test_a_grieving_voice_that_is_slow_by_design_is_not_a_pace_fault():
    from app.audiodrama.mixer import Mixer
    from app.audiodrama.models import Take, WordTime
    from app.audiodrama.qa import QualityChecker
    cfg = ai_config.audiodrama_settings()
    script = ScriptParser(cfg).parse("x\nCast\nراوی  Bill pqHfZKP75CvOlQylNhV4 narrator\nپدر  Mard vJZ82xJdoy9JqX5RmoBD man\n=====\nScene 1 — x\n=====\nپدر  «x»\n  <mourning_trembling>دخترم… نه.\n", "fa")
    take = Take(line_id="L001", path="x", words=[WordTime("دخترم", 0.1, 1.5), WordTime("نه", 1.6, 2.9)], duration=3.0, voice_id="v")
    found = QualityChecker(Mixer(cfg.mix, cfg.seed, cfg.loudness), cfg).takes(script, {"L001": take})
    assert not [f for f in found if f.kind == "pace"]
