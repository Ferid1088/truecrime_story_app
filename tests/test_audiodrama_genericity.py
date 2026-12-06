"""The drama works for any case: nothing that ships holds a case's names or numbers, and the steps run on a differently shaped second fixture (another language, other spaces, another cast and structure)."""

from __future__ import annotations

import asyncio

import numpy as np
from audiodrama_support import RATE, FakeGen, FakeSounds, FakeVoices

from app.audiodrama import media
from app.audiodrama.agents import InteractionDirector
from app.audiodrama.parser import ScriptParser
from app.audiodrama.production import DramaProduction
from app.audiodrama.studio import SoundStudio, TakeStudio
from app.core.ai_config import ai_config
from scripts.check_case_specifics import CASE_TERMS, scan

CFG = ai_config.audiodrama_settings()

# A second case of another shape: English, a courtroom and a car, three roles, no Persian anywhere, a narrator who opens and closes.
SECOND_CASE = f"""x
Cast
Narrator  Bill {CFG.narrator_voice_id} narrator
Usher  Tom 21m00Tcm4TlvDq8ikWAM man, formal
Clerk  Anna JBFqnCBsd6RMkjVDRZzb woman, calm
=====
Scene 1 — hall
=====
(space: courtroom)
Narrator
  The hearing opens.
Usher
  All rise for the court.
Clerk
  The court is in session.
=====
Scene 2 — drive
=====
(space: car)
Clerk
  We should go now.
Usher
  Yes, I will drive.
"""


def test_nothing_that_ships_holds_a_case_specific_name_or_number():
    assert scan() == []


def test_the_check_finds_a_case_name(tmp_path):
    target = tmp_path / "prompts"
    target.mkdir()
    (target / "p.md").write_text("The victim, Sarah, lives in case 448.", encoding="utf-8")
    assert len(scan(tmp_path, ("prompts",))) == 1 and CASE_TERMS


def test_the_staging_and_the_mix_run_on_a_second_case_of_another_shape(tmp_path):
    script = ScriptParser().parse(SECOND_CASE, "en")
    sounds = FakeSounds()
    production = DramaProduction(tmp_path, TakeStudio(tmp_path, FakeVoices()), SoundStudio(tmp_path, sounds), InteractionDirector(gen=FakeGen(plan={})))
    asyncio.run(production.prepare(script, tmp_path / "r.review"))
    result = asyncio.run(production.render(script, tmp_path / "r.mp3", tmp_path / "r.review", approved=True))
    rooms = {b.cue_id: b for b in result.timeline.beds if b.kind == "room"}
    assert set(rooms) == {"room:S1", "room:S2"} and {s[0] for s in sounds.prompts} == {CFG.space.spaces["courtroom"].bed_prompt, CFG.space.spaces["car"].bed_prompt}
    assert all(abs(media.measure_loudness(b.path)[0] - CFG.sound.reference_lufs["bed"]) < 0.5 for b in rooms.values())
    assert result.report.digital_gaps == []
    master = media.decode(tmp_path / "r.mp3", RATE)
    assert len(master) / RATE > 3 and float(np.abs(master).max()) < 1.0
