"""The scene pictures the opening paints and the helpers other image tests share: what a scene may not contain and the cost from the tokens the model reports (only the output image tokens have a rate)."""

import io

import pytest
from PIL import Image
from test_host import _plan_story

from app.core import files
from app.covers import images as IM
from app.db.models import CoverProposal
from app.documentary import storage
from app.providers.image.apimaster import ImageResult

USAGE = {"input_tokens": 74, "input_tokens_details": {"text_tokens": 74, "image_tokens": 0}, "output_tokens": 1584,
         "output_tokens_details": {"image_tokens": 1584, "text_tokens": 0, "reasoning_tokens": 0}, "total_tokens": 1658}
SCENE = "A front door standing slightly open at night, a narrow strip of warm light falling across the dark floor"


def png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 48), (10, 20, 40)).save(buffer, "PNG")
    return buffer.getvalue()


class FakeImages:
    def __init__(self, results):
        self.results, self.calls = list(results), []

    async def generate(self, model, prompt, size, timeout_s):
        self.calls.append((model, prompt, size))
        return self.results.pop(0)


def good(usage=USAGE):
    return ImageResult(ok=True, content=png(), usage=usage, request_id="1794", duration_ms=39200)


def bad():
    return ImageResult(ok=False, error="200: {'error': 'busy'}", duration_ms=1500)


@pytest.fixture()
def cover(db_session, monkeypatch, tmp_path):
    case, _, _ = _plan_story(db_session)
    monkeypatch.setattr(storage, "case_dir", lambda case_id: tmp_path / "cases" / str(case_id))
    monkeypatch.setattr(files, "is_allowed", lambda path: True)
    row = CoverProposal(case_id=case.id, language="en", cover_key="long", kind="long", status="proposed", title="The open door", scene_prompt=SCENE)
    db_session.add(row)
    db_session.commit()
    return case, row


def test_a_scene_with_a_person_a_victim_or_a_weapon_is_refused():
    assert IM.scene_issues(SCENE) == []
    assert IM.scene_issues("A man with a pistol in a dark hall") and IM.scene_issues("The victim lying on the floor")


def test_only_the_output_image_tokens_are_priced_at_the_configured_rate():
    usd, tokens = IM.priced(USAGE, "gpt-image-2.6-flare")
    assert usd == round(1584 * 30 / 1_000_000, 6) == 0.04752
    assert tokens == {"text_tokens_in": 74, "image_tokens_in": 0, "text_tokens_out": 0, "image_tokens_out": 1584}
    assert IM.priced({}, "gpt-image-2.6-flare")[0] is None and IM.priced(USAGE, "unknown-model")[0] is None
