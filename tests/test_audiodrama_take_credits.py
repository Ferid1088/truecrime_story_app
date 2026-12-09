"""What a take cost is what the provider charged for the calls the take itself made, never a share of a counter that other takes also move."""

from __future__ import annotations

import asyncio
from dataclasses import replace

from audiodrama_support import FakeVoices

from app.audiodrama.models import Character, Line
from app.audiodrama.studio import TakeStudio
from app.core.ai_config import ai_config


class Charging(FakeVoices):
    async def synthesize(self, request):
        return replace(await super().synthesize(request), character_cost=int(len(request.text) * 0.44))


class Silent(FakeVoices):
    async def synthesize(self, request):
        return replace(await super().synthesize(request), character_cost=None)


def test_a_take_carries_the_credits_of_its_own_calls_a_cached_take_none_and_a_call_without_a_price_is_marked(tmp_path):
    cfg = ai_config.audiodrama_settings()
    studio = TakeStudio(tmp_path, provider=Charging(), cfg=cfg)
    person = Character(key="x", voice_id="V" * 20)
    short, long_ = Line(id="L1", speaker="x", text="Two words."), Line(id="L2", speaker="x", text="This one is a good deal longer than the first one, with more words in it.")

    async def both():
        return await asyncio.gather(studio.take(person, short, "en"), studio.take(person, long_, "en"))

    a, b = asyncio.run(both())          # voiced at the same time
    assert a.credits == int(len("Two words.") * 0.44) and b.credits == int(len(long_.text) * 0.44) and a.credits < b.credits
    assert asyncio.run(studio.take(person, short, "en")).credits == 0          # found by its content: nothing is paid again
    free = TakeStudio(tmp_path / "other", provider=Silent(), cfg=cfg)
    unpriced = asyncio.run(free.take(person, short, "en"))
    assert unpriced.unpriced and unpriced.credits == 0
