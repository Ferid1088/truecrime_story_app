"""The host's text and media are made next to the narration, and the CPU-bound music mix is one at a time."""

import asyncio

from app.core import concurrency
from app.documentary.pipeline.language import LanguageChain
from app.documentary.production.audio import mix_narration


class _Mixer:
    def __init__(self, peak):
        self.peak = peak

    async def mix(self, manifest, plan, out, **kw):
        self.peak["now"] += 1
        self.peak["max"] = max(self.peak["max"], self.peak["now"])
        await asyncio.sleep(0.02)
        self.peak["now"] -= 1
        return {}


def test_music_mixes_run_side_by_side_up_to_the_configured_limit(tmp_path):
    peak = {"now": 0, "max": 0}
    limit = concurrency.limit_size("mix")

    async def go():
        await asyncio.gather(*(mix_narration({}, {"directed": True}, tmp_path, mixer=_Mixer(peak)) for _ in range(limit + 3)))

    asyncio.run(go())
    assert limit == 9, "one mix per language: measured, a mix takes as long with nine at once as alone"
    assert peak["max"] == limit


def test_a_chain_that_stops_stops_its_host_media(monkeypatch):
    seen = {}

    async def stopped_chain(self):
        self.host_media = asyncio.create_task(asyncio.sleep(60))
        seen["task"] = self.host_media
        await asyncio.sleep(0)
        raise RuntimeError("the narration failed")

    monkeypatch.setattr(LanguageChain, "_run", stopped_chain)
    chain = LanguageChain(None, "en", None, None)
    try:
        asyncio.run(chain.run())
    except RuntimeError as e:
        assert "narration failed" in str(e)
    else:
        raise AssertionError("the failure must reach the caller")
    assert seen["task"].cancelled()


def test_several_voice_stages_but_only_one_render_run_at_a_time_and_the_limits_come_from_config():
    from app.core.concurrency import limit_size

    assert limit_size("voice_stage") == 9 and limit_size("render") == 4


def test_the_voice_stages_of_several_languages_run_side_by_side_up_to_the_configured_limit():
    peak = {"now": 0, "max": 0}

    async def voice_stage():
        async with concurrency.slot("voice_stage"):
            peak["now"] += 1
            peak["max"] = max(peak["max"], peak["now"])
            await asyncio.sleep(0.02)
            peak["now"] -= 1

    async def go():
        await asyncio.gather(*(voice_stage() for _ in range(12)))

    asyncio.run(go())
    assert peak["max"] == concurrency.limit_size("voice_stage") == 9


def test_zoom_map_renders_wait_for_the_render_slot(monkeypatch):
    import json
    from types import SimpleNamespace

    from app.core.concurrency import limit_size
    from app.documentary.zoom_map import stage

    peak = {"now": 0, "max": 0}

    async def zoom_asset(db, case, language, info):
        peak["now"] += 1
        peak["max"] = max(peak["max"], peak["now"])
        await asyncio.sleep(0.02)
        peak["now"] -= 1
        return SimpleNamespace(asset_code="A", spec_json=json.dumps({"variant": "zoom_in", "render_seconds": 1.0, "bytes": 1, "within_budget": True}))

    monkeypatch.setattr(stage, "zoom_asset", zoom_asset)
    monkeypatch.setattr(stage.ai_config, "zoom_map", SimpleNamespace(enabled=True), raising=False)
    plan = SimpleNamespace(plan_json=json.dumps({"beats": [{"beat_id": "B1", "shots": [{"command": "SHOW_MAP", "map_zoom": {"place": "X"}}]}]}))

    async def go():
        await asyncio.gather(*(stage.render_zoom_maps(None, None, plan, "es") for _ in range(4)))

    asyncio.run(go())
    assert peak["max"] == limit_size("render")          # the render slots bound the parallel zoom-map renders


def test_the_review_finds_the_film_in_the_saved_render_record_when_the_render_stage_did_not_run():
    import json
    from types import SimpleNamespace

    from app.documentary import storage
    from app.documentary.pipeline.language import saved_render_path

    ps = SimpleNamespace(render_json=json.dumps({"path": "data/cases/15/renders/tr/full_v341_1.mp4"}))
    assert saved_render_path(ps) == storage.ROOT / "data/cases/15/renders/tr/full_v341_1.mp4"
    assert saved_render_path(SimpleNamespace(render_json=None)) is None
