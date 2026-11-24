"""The owner's rule for the photograph on a cover: exactly one visible face, and a woman's. The check is made once per file and kept; a changed file is checked again."""

import asyncio
import json

import pytest

from app.covers import face_rule as FR
from app.db.models import VisualAsset
from app.providers.generation.base import GenerationResult


class Vision:
    def __init__(self, answers):
        self.answers, self.calls = list(answers), 0

    async def __call__(self, name, gen, user, images=None, **kw):
        self.calls += 1
        assert name == "covers.face_check" and images
        return self.answers.pop(0), GenerationResult(text="{}", model="m", provider="fake")


@pytest.fixture()
def photo(db_session, tmp_path, monkeypatch):
    from PIL import Image

    from app.db.models import Case

    case = Case(canonical_title="Face rule", slug="face-rule-test", language="en")
    db_session.add(case)
    db_session.commit()
    path = tmp_path / "p.jpg"
    Image.new("RGB", (400, 500), (120, 120, 120)).save(path)
    row = VisualAsset(case_id=case.id, asset_code="VIS_FACE1", asset_type="image", entities_json="[]", asset_role="portrait", story_functions_json="[]", provider="test", rights_status="open",
                      verification_status="verified", reveals_json="[]", has_original_audio=False, human_override=False, local_path=str(path), width=400, height=500, sha256="a" * 64, spec_json="{}")
    db_session.add(row)
    db_session.commit()

    async def checked(asset):
        return path

    monkeypatch.setattr(FR, "checked_image", checked)
    monkeypatch.setattr(FR.IM, "data_url", lambda p: "data:image/jpeg;base64,AAAA")
    monkeypatch.setattr(FR, "get_generation_provider", lambda: object())
    yield case, row
    db_session.delete(row)
    db_session.delete(case)
    db_session.commit()


def test_only_one_visible_female_face_passes_and_the_answer_is_kept_for_the_file(db_session, photo, monkeypatch):
    case, row = photo
    vision = Vision([{"faces": 1, "face_is": "female", "female_faces": 1, "female_face_box": [0.3, 0.1, 0.7, 0.5], "ok": True, "why": "one woman"}])
    monkeypatch.setattr(FR, "run_agent", vision)
    first = asyncio.run(FR.inspect(db_session, case, row))
    again = asyncio.run(FR.inspect(db_session, case, row))
    assert first["ok"] and again == first and vision.calls == 1 and FR.passes(row)
    row.sha256 = "b" * 64                                               # another file: the kept answer does not count
    assert FR.verdict(row) is None and not FR.passes(row)


@pytest.mark.parametrize("answer", [
    {"faces": 2, "face_is": "female", "female_faces": 1, "ok": True, "why": "a woman and a man"},
    {"faces": 1, "face_is": "male", "female_faces": 0, "ok": True, "why": "a man"},
    {"faces": 0, "face_is": "none", "female_faces": 0, "ok": False, "why": "no face"},
    {"faces": 1, "face_is": "unclear", "female_faces": 0, "ok": True, "why": "cannot tell"},
])
def test_two_faces_a_male_face_no_face_or_an_unclear_face_never_pass_even_if_the_model_says_ok(db_session, photo, monkeypatch, answer):
    case, row = photo
    monkeypatch.setattr(FR, "run_agent", Vision([answer]))
    assert asyncio.run(FR.inspect(db_session, case, row))["ok"] is False and not FR.passes(row)


def test_an_answer_without_a_face_count_is_an_error_not_a_pass(db_session, photo, monkeypatch):
    case, row = photo
    monkeypatch.setattr(FR, "run_agent", Vision([{"ok": True}]))
    with pytest.raises(FR.FaceRuleError):
        asyncio.run(FR.inspect(db_session, case, row))
    assert FR.verdict(row) is None and json.loads(row.spec_json or "{}").get("cover_face") is None


def test_the_crop_window_is_the_face_widened_kept_inside_the_image_and_four_to_five():
    left, top, right, bottom = FR.window((1000, 1000), [0.4, 0.2, 0.6, 0.4], 0.9, 0.8)
    assert (right - left) / (bottom - top) == pytest.approx(0.8, abs=0.01) and 0 <= left < right <= 1000 and 0 <= top < bottom <= 1000
    edge = FR.window((1000, 1000), [0.9, 0.0, 1.0, 0.2], 0.9, 0.8)
    assert 0 <= edge[0] and edge[2] <= 1000 and 0 <= edge[1] and edge[3] <= 1000


def test_a_photograph_with_other_faces_beside_one_woman_is_cut_to_her_face_and_the_cut_must_pass_too(db_session, photo, monkeypatch, tmp_path):
    from PIL import Image

    case, row = photo
    big = tmp_path / "big.jpg"
    Image.new("RGB", (1000, 1250), (90, 90, 90)).save(big)
    row.local_path, row.width, row.height, row.entity_key = str(big), 1000, 1250, "woman"
    db_session.commit()
    answers = [{"faces": 3, "face_is": "unclear", "female_faces": 1, "female_face_box": [0.4, 0.2, 0.6, 0.4], "ok": False, "why": "a family"},
               {"faces": 1, "face_is": "female", "female_faces": 1, "female_face_box": [0.3, 0.3, 0.7, 0.7], "ok": True, "why": "her face"}]
    monkeypatch.setattr(FR, "run_agent", Vision(answers))
    monkeypatch.setattr(FR.storage, "resolve", lambda p: big)
    monkeypatch.setattr(FR.storage, "rel", lambda p: str(p))
    monkeypatch.setattr(FR.storage, "ROOT", tmp_path)
    cut = asyncio.run(FR.crop_to_face(db_session, case, row, "woman"))
    assert cut is not None and cut.provider == "cover_crop" and cut.entity_key == "woman" and cut.cover_photo and FR.passes(cut) and json.loads(cut.spec_json)[FR.CROP] == row.id
    assert asyncio.run(FR.crop_to_face(db_session, case, row, "woman")).id == cut.id                       # cut once
    db_session.delete(cut)
    db_session.commit()


def test_a_photograph_with_two_women_or_a_cut_that_fails_the_rule_is_not_cut(db_session, photo, monkeypatch, tmp_path):
    case, row = photo
    monkeypatch.setattr(FR, "run_agent", Vision([{"faces": 2, "face_is": "female", "female_faces": 2, "female_face_box": None, "ok": False, "why": "two women"}]))
    assert asyncio.run(FR.crop_to_face(db_session, case, row, "woman")) is None
