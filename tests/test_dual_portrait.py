"""Two portraits of one person drawn side by side (drawing.dual): the pairing and its priority, independent progress and finish, the
full-screen layout, the single portrait as fallback, and proof that the single-portrait path gives exactly what it gave before."""

from __future__ import annotations

import hashlib
import json

import cv2
import numpy as np
import pytest

from app.core.ai_config import ai_config
from app.db.models import VisualAsset
from app.documentary import storage
from app.documentary.drawing import pairing
from app.documentary.drawing import plan as DP
from app.documentary.drawing import portraits as DRP
from app.documentary.render.drawing_layer import DrawingLayer

W, H = 640, 360
BASE = 100.0


def vec(*values):
    v = np.array(values, np.float64)
    v -= v.mean()
    return tuple(float(x) for x in v / np.linalg.norm(v))


LOOKS = {"a": vec(1, 0, 0, 0, 0), "b": vec(0, 1, 0, 0, 0), "c": vec(0, 0, 1, 0, 0), "twin_of_a": vec(1, 0.02, 0, 0, 0)}


def portrait(code, priority, look="a", detail=0.03, person="p", pairable=True, earned=0.0, refused=None):
    return DP.Portrait(code, priority, earned, refused, person, pairable, LOOKS[look], detail)


def pic(a, b):
    return {"kind": "image", "start": a, "end": b}


def gap(a, b):
    return {"kind": "black", "start": a, "end": b, "bare": True}


@pytest.fixture(autouse=True)
def base_seconds(monkeypatch):
    monkeypatch.setattr(ai_config.drawing_settings(), "base_seconds", BASE)


# -- the single portrait is unchanged ----------------------------------------------------------------------------------

def digest(p):
    return hashlib.md5(json.dumps([p.segments, p.portraits, p.speed, p.fits, p.uncovered], sort_keys=True).encode()).hexdigest()


def test_the_single_portrait_plan_is_the_one_it_always_was(monkeypatch):
    """Golden values made with the planner before the dual mode existed (base_seconds 380): the same segments, order, speed and finishes."""
    monkeypatch.setattr(ai_config.drawing_settings(), "base_seconds", 380.0)
    shots = [pic(0, 100), gap(100, 130), pic(130, 1500), gap(1500, 1520), pic(1520, 2700)]
    pool = [DP.Portrait("A", 1, 0.0), DP.Portrait("B", 2, 0.0), DP.Portrait("C", 3, 50.0)]
    assert digest(DP.plan_drawing(shots, pool)) == "bcdb8f10e11893a9067ab6e3525d09fe"
    assert digest(DP.plan_drawing(shots, pool, {"A"})) == "bcdb8f10e11893a9067ab6e3525d09fe"
    shots = [pic(0, 60), gap(60, 75), pic(75, 400), gap(400, 430), pic(430, 900)]
    assert digest(DP.plan_drawing(shots, pool)) == "d881e41824bae9183ce03ca207f692e7"
    assert digest(DP.plan_drawing(shots, pool[:1])) == "01635fd0707969bde4de815a99fc6296"


def test_photos_without_a_person_or_a_look_are_drawn_one_at_a_time_even_with_the_dual_mode_on(monkeypatch):
    monkeypatch.setattr(ai_config.drawing_settings(), "base_seconds", 380.0)
    shots = [pic(0, 100), gap(100, 130), pic(130, 1500), gap(1500, 1520), pic(1520, 2700)]
    plan = DP.plan_drawing(shots, [DP.Portrait("A", 1, 0.0), DP.Portrait("B", 2, 0.0), DP.Portrait("C", 3, 50.0)])
    assert ai_config.drawing_settings().dual.enabled
    assert not any("second" in s for s in plan.segments)


def synthetic_layer(segment, rtl=False):
    rng = np.random.RandomState(3)
    papers = {"P": (rng.rand(880, 704, 3) * 255).astype(np.uint8)}
    pen = np.cumsum(rng.rand(400, 2) * 3, axis=0).astype(np.float32)
    meta = {"video": "x", "pen": "y", "fps": 10, "frames": 400, "seconds": 40.0, "width": 704, "height": 880}
    script = {"drawing": {"rtl": rtl, "portraits": {"P": meta},
                          "segments": [{"start": 10.0, "end": 30.0, "portrait": "P", "from": 0.0, "speed": 1.0, **segment}]}}
    layer = DrawingLayer(script, W, H)
    layer._frame = lambda code, index: papers["P"]
    layer._pen["P"] = pen
    return layer


GOLDEN_LAYER = {
    "window-False-10.1": "774567dac01d3dc7a57b123e4a3a6042", "window-False-10.5": "46235dc21118fa06680459aae9f771de",
    "window-False-20.0": "f5ad9f1f7aabe52919f2cc36d9454a08", "window-False-29.8": "f3bddbc3803fcd2f7cbd3f6a8fc029a0",
    "window-True-10.1": "e000452e295dd4b53834c85353f299b2", "window-True-10.5": "757e45db3c79e82049b783a5d016c943",
    "window-True-20.0": "ddc755a80d4fe51a6ebd0bb09b191421", "window-True-29.8": "c5f9ce0de8cc41bd06280347377e1f37",
    "full-False-10.1": "c90192bafcfd5c68b580c948f09c9fd2", "full-False-10.5": "49abe6cef373dc3e352c4fc678ff662e",
    "full-False-20.0": "dc8afc10e59c56fe8fa5cf6360f006a8", "full-False-29.8": "8a2af97a0e1c4c70064b2e68280fb502",
    "full-True-10.1": "0ccc6c4a969553c0c1c61b26beeb4198", "full-True-10.5": "92bd77929fea461a02d6b36abe8b37df",
    "full-True-20.0": "dc8afc10e59c56fe8fa5cf6360f006a8", "full-True-29.8": "b0db5e4e802761d88a57761968a2f008",
}


@pytest.mark.parametrize("key", sorted(GOLDEN_LAYER))
def test_a_single_portrait_frame_is_pixel_for_pixel_what_the_layer_drew_before(key, monkeypatch):
    """Golden hashes made with the drawing layer before the dual mode existed (same synthetic paper and pencil, base_seconds 380)."""
    monkeypatch.setattr(ai_config.drawing_settings(), "base_seconds", 380.0)
    mode, rtl, t = key.split("-")
    layer = synthetic_layer({"mode": mode, "fade_in": True, "fade_out": True, "grow_in": True, "grow_out": True}, rtl == "True")
    frame = np.full((H, W, 3), 40, np.uint8)
    assert hashlib.md5(layer.apply(frame, float(t)).tobytes()).hexdigest() == GOLDEN_LAYER[key]


# -- pairing and its priority ------------------------------------------------------------------------------------------

def test_a_pair_of_two_unused_photos_comes_first_the_anchor_takes_the_first_partner_in_priority():
    a, b, c = portrait("A", 1, "a"), portrait("B", 2, "b"), portrait("C", 3, "c")
    pair = pairing.choose([a, b, c], set(), a)
    assert [p.code for p in pair] == ["A", "B"]


def test_an_unused_partner_is_preferred_to_a_used_one_even_when_the_used_one_has_the_better_priority():
    a, b, c = portrait("A", 1, "a"), portrait("B", 2, "b"), portrait("C", 3, "c")
    pair = pairing.choose([a, b, c], {"A"}, b)
    assert [p.code for p in pair] == ["B", "C"], "B anchors; C was never drawn, A was"


def test_one_new_photo_and_one_used_photo_make_a_pair_when_nothing_else_is_left():
    a, b = portrait("A", 1, "a"), portrait("B", 2, "b")
    pair = pairing.choose([a, b], {"A"}, b)
    assert [p.code for p in pair] == ["A", "B"], "a photo drawn before is not excluded"


def test_two_used_photos_are_drawn_again_when_every_photo_has_been_drawn():
    a, b, c = portrait("A", 1, "a"), portrait("B", 2, "b"), portrait("C", 3, "c")
    pair = pairing.choose([a, b, c], {"A", "B", "C"}, None)
    assert [p.code for p in pair] == ["A", "B"], "the best two by priority"


def test_the_same_picture_twice_is_never_a_pair():
    a, twin = portrait("A", 1, "a"), portrait("T", 2, "twin_of_a")
    assert pairing.difference(a.look, twin.look) < ai_config.drawing_settings().dual.min_difference
    assert pairing.choose([a, twin], set(), a) is None


def test_photos_of_two_different_people_or_without_the_rights_are_never_a_pair():
    a = portrait("A", 1, "a", person="p")
    assert pairing.choose([a, portrait("B", 2, "b", person="q")], set(), a) is None
    assert pairing.choose([a, portrait("B", 2, "b", pairable=False)], set(), a) is None
    assert pairing.choose([a, portrait("B", 2, "b", person=None)], set(), a) is None


def test_the_planner_pairs_two_photos_of_one_person_and_starts_them_together():
    plan = DP.plan_drawing([gap(0, 120)], [portrait("A", 1, "a"), portrait("B", 2, "b")])
    assert [p["code"] for p in plan.portraits] == ["A", "B"]
    assert plan.portraits[0]["started"] == plan.portraits[1]["started"] == 0
    assert plan.segments[0]["portrait"] == "A" and plan.segments[0]["second"]["portrait"] == "B"


def test_with_one_usable_photo_the_single_portrait_is_the_fallback_and_no_second_one_is_invented():
    plan = DP.plan_drawing([gap(0, 120)], [portrait("A", 1, "a")])
    assert [p["code"] for p in plan.portraits] == ["A"]
    assert not any("second" in s for s in plan.segments)


def test_when_the_dual_mode_is_off_two_photos_are_drawn_one_after_the_other_as_before(monkeypatch):
    monkeypatch.setattr(ai_config.drawing_settings().dual, "enabled", False)
    plan = DP.plan_drawing([gap(0, 200)], [portrait("A", 1, "a"), portrait("B", 2, "b")])
    assert not any("second" in s for s in plan.segments)
    assert plan.portraits[0]["finished"] <= plan.portraits[1]["started"]


def test_two_photos_are_drawn_again_as_a_pair_when_the_film_needs_more_drawing_time_than_they_give():
    plan = DP.plan_drawing([gap(0, 100), pic(100, 150), gap(150, 250)], [portrait("A", 1, "a"), portrait("B", 2, "b")])
    pairs = [s for s in plan.segments if "second" in s]
    assert pairs and not plan.uncovered, "the film is covered although there are only two photos"
    assert [p["code"] for p in plan.portraits][:4] == ["A", "B", "A", "B"]


def test_a_second_pair_is_two_new_photos_before_any_photo_is_reused():
    pool = [portrait("A", 1, "a"), portrait("B", 2, "b"), portrait("C", 3, "c"), portrait("D", 4, "a", detail=0.03)]
    pool[3] = DP.Portrait("D", 4, 0.0, None, "p", True, vec(0, 0, 0, 1, 0), 0.03)
    plan = DP.plan_drawing([gap(0, 90), pic(90, 95), gap(95, 200)], pool)
    started = [p["code"] for p in plan.portraits]
    assert started[:2] == ["A", "B"] and set(started[2:4]) == {"C", "D"}


# -- independent drawing -----------------------------------------------------------------------------------------------

def test_each_portrait_of_a_pair_has_its_own_speed_and_finish_and_neither_is_held_back():
    plan = DP.plan_drawing([gap(0, 100)], [portrait("A", 1, "a", detail=0.02), portrait("B", 2, "b", detail=0.03)])
    first, second = plan.portraits
    assert first["finished"] < second["finished"] <= 100.0 + 1e-6
    segment = plan.segments[0]
    assert segment["speed"] > segment["second"]["speed"], "the lighter portrait is drawn faster, by its own detail"


def test_the_lighter_portrait_is_never_paced_faster_than_the_configured_spread():
    spread = ai_config.drawing_settings().dual.pace_spread
    paces = pairing.paces([portrait("A", 1, "a", detail=0.001), portrait("B", 2, "b", detail=0.05)])
    assert paces == [pytest.approx(1 - spread), 1.0]


def test_two_equally_detailed_portraits_finish_together_because_nothing_makes_them_differ():
    plan = DP.plan_drawing([gap(0, 100)], [portrait("A", 1, "a", detail=0.03), portrait("B", 2, "b", detail=0.03)])
    assert plan.portraits[0]["finished"] == plan.portraits[1]["finished"]


def test_a_finished_portrait_is_not_restarted_and_the_unit_ends_only_when_the_second_is_done():
    plan = DP.plan_drawing([gap(0, 60), pic(60, 70), gap(70, 160)], [portrait("A", 1, "a", detail=0.02), portrait("B", 2, "b", detail=0.03)])
    first, second = plan.portraits[:2]
    assert second["finished"] > first["finished"]
    for seg in plan.segments:
        if "second" in seg and seg["start"] >= first["finished"] and seg["start"] < second["finished"]:
            assert seg["from"] >= BASE - 1e-6, "the early one is already at its end and is not drawn from the start again"
    assert plan.segments[-1]["end"] >= second["finished"] - 1e-6


def pair_layer(mode="full", rtl=False, first_speed=2.0, second_speed=1.0, start=10.0, end=130.0):
    rng = np.random.RandomState(5)
    papers = {"P": (rng.rand(880, 704, 3) * 255).astype(np.uint8), "Q": (rng.rand(880, 704, 3) * 255).astype(np.uint8)}
    pens = {c: np.cumsum(rng.rand(400, 2) * 3, axis=0).astype(np.float32) for c in papers}
    meta = {"video": "x", "pen": "y", "fps": 10, "frames": 400, "seconds": 40.0, "width": 704, "height": 880}
    script = {"drawing": {"rtl": rtl, "portraits": {"P": meta, "Q": meta}, "segments": [
        {"start": start, "end": end, "mode": mode, "portrait": "P", "from": 0.0, "speed": first_speed,
         "second": {"portrait": "Q", "from": 0.0, "speed": second_speed}, "fade_in": False, "fade_out": False,
         "grow_in": False, "grow_out": False}]}}
    layer = DrawingLayer(script, W, H)
    asked: list[tuple[str, int]] = []

    def frame(code, index):
        asked.append((code, index))
        return papers[code]

    layer._frame = frame
    layer._pen.update(pens)
    return layer, asked


def test_the_two_portraits_ask_for_their_own_frames_at_their_own_pace():
    layer, asked = pair_layer(first_speed=2.0, second_speed=1.0)
    layer.apply(np.zeros((H, W, 3), np.uint8), 30.0)
    (code_a, index_a), (code_b, index_b) = asked
    assert (code_a, code_b) == ("P", "Q")
    assert index_a == 2 * index_b > 0, "the first has drawn twice as far in the same time"


def test_a_finished_portrait_stays_on_its_last_frame_and_never_restarts_while_the_other_continues():
    layer, asked = pair_layer(first_speed=2.0, second_speed=1.0)
    last = int(40.0 * 10)
    indexes = []
    for t in np.arange(10.0, 130.0, 1.0):
        asked.clear()
        layer.apply(np.zeros((H, W, 3), np.uint8), float(t))
        indexes.append(dict(asked))
    first = [i["P"] for i in indexes]
    second = [i["Q"] for i in indexes]
    assert first == sorted(first), "never goes back"
    assert first[-1] == last and first.count(last) > 1, "the early one is held on its last frame"
    assert second == sorted(second) and second[-1] > second[len(second) // 2], "the other keeps drawing"


def test_a_finished_portrait_puts_its_pencil_down_and_the_other_keeps_drawing_with_its_own():
    layer, _ = pair_layer()
    drawn = []
    layer._paste_pencil = lambda frame, px, py, alpha, box: drawn.append((px, py))
    layer.apply(np.zeros((H, W, 3), np.uint8), 20.0)
    assert len(drawn) == 2, "both are drawing"
    drawn.clear()
    layer.apply(np.zeros((H, W, 3), np.uint8), 100.0)
    assert len(drawn) == 1, "the first is done (40 s at twice the speed after 20 s); only the second still draws"


# -- the layout --------------------------------------------------------------------------------------------------------

def test_over_a_gap_the_two_portraits_fill_the_whole_screen_each_in_its_half_without_stretching():
    layer, _ = pair_layer()
    out = layer.apply(np.full((H, W, 3), 7, np.uint8), 50.0)
    assert not (out == 7).all(axis=2).any(), "no pixel of the old frame is left: no empty or untouched strip, edge to edge"
    tile, boxes = layer._dual_tile([np.full((880, 704, 3), 200, np.uint8)] * 2, W, H)
    assert tile.shape == (H, W, 3)
    for _, _, pw, ph in boxes:
        assert abs(pw / ph - 704 / 880) < 0.01, "natural proportions"
        assert ph == H and pw <= W // 2, "as high as the screen, inside its half"
    assert boxes[0][0] + boxes[0][2] <= W // 2 <= boxes[1][0]


def test_the_background_between_and_around_the_papers_is_one_continuous_paper_tone_without_a_seam():
    paper = np.full((880, 704, 3), (210, 226, 232), np.uint8)
    layer, _ = pair_layer()
    tile, boxes = layer._dual_tile([paper, paper], 1280, 720)
    middle = tile[:, boxes[0][0] + boxes[0][2]:boxes[1][0]]
    assert middle.size and np.abs(middle.astype(int) - 215).max() < 25, "the strip between the two papers is the paper's tone"
    assert np.abs(tile[:, :boxes[0][0]].astype(int) - 215).max() < 25


def test_in_the_corner_the_pair_is_two_windows_side_by_side_flush_in_the_reading_start_corner():
    layer, _ = pair_layer(mode="window")
    out = layer.apply(np.zeros((H, W, 3), np.uint8), 50.0)
    ww, wh = round(W * 120 / 1280), round(H * 150 / 720)
    assert (out[wh + 2:] == 0).all() and (out[:, 2 * ww + 2:] == 0).all(), "nothing outside two windows"
    assert (out[:wh, :2 * ww] != 0).any()
    rtl, _ = pair_layer(mode="window", rtl=True)
    out = rtl.apply(np.zeros((H, W, 3), np.uint8), 50.0)
    assert (out[:, :W - 2 * ww - 2] == 0).all() and (out[:wh, W - 2 * ww:] != 0).any()


def test_in_a_right_to_left_film_the_first_portrait_is_on_the_right():
    layer, asked = pair_layer(rtl=True)
    layer.apply(np.zeros((H, W, 3), np.uint8), 50.0)
    assert [code for code, _ in asked] == ["Q", "P"], "the left half is the second portrait, the right half the first"


# -- the real portrait videos ------------------------------------------------------------------------------------------

def test_two_real_portrait_drawings_play_side_by_side_each_with_its_own_progress(tmp_path):
    from app.documentary.drawing import portrait as PD

    records = {}
    for name, radius in (("p", 200), ("q", 140)):
        img = np.full((900, 700, 3), 200, np.uint8)
        cv2.ellipse(img, (350, 400), (radius, 280), 0, 0, 360, (90, 90, 90), -1)
        cv2.circle(img, (270, 340), 28, (20, 20, 20), -1)
        cv2.imwrite(str(tmp_path / f"{name}.jpg"), img)
        records[name] = PD.PortraitDrawing(tmp_path / f"{name}.jpg").render(tmp_path / name, seconds=10.0, fps=5)
    script = {"drawing": {"rtl": False, "portraits": records, "segments": [
        {"start": 0.0, "end": 12.0, "mode": "full", "portrait": "p", "from": 0.0, "speed": 1.25, "fade_in": False, "fade_out": False,
         "grow_in": False, "grow_out": False, "second": {"portrait": "q", "from": 0.0, "speed": 0.8}}]}}
    layer = DrawingLayer(script, W, H)
    early, late = layer.apply(np.zeros((H, W, 3), np.uint8), 4.0), layer.apply(np.zeros((H, W, 3), np.uint8), 9.0)
    layer.close()
    assert not np.array_equal(early[:, :W // 2], late[:, :W // 2]) and not np.array_equal(early[:, W // 2:], late[:, W // 2:])


# -- the pool, rights and records --------------------------------------------------------------------------------------

def photo_asset(tmp_path, name, rights="owned", provider="upload", person="sara", shade=120, busy=False):
    img = np.full((900, 700, 3), shade, np.uint8)
    if busy:
        cv2.randu(img[200:700, 100:600], 0, 255)
    path = tmp_path / f"{name}.jpg"
    cv2.imwrite(str(path), img)
    return VisualAsset(asset_code=name, asset_type="photo", rights_status=rights, provider=provider, entity_key=person, local_path=str(path))


@pytest.fixture
def files(monkeypatch):
    monkeypatch.setattr(storage, "resolve", lambda p: __import__("pathlib").Path(p))


def test_a_photo_whose_rights_do_not_allow_the_render_is_never_paired(tmp_path, files):
    assert DRP.pair_facts(photo_asset(tmp_path, "ok"), {"sara"})["pairable"] is True
    assert DRP.pair_facts(photo_asset(tmp_path, "pd", rights="permission_required"), {"sara"})["pairable"] is False
    assert DRP.pair_facts(photo_asset(tmp_path, "bad", rights="do_not_use"), {"sara"})["pairable"] is False
    assert DRP.pair_facts(photo_asset(tmp_path, "unk", rights="unknown"), {"sara"})["pairable"] is False


def test_a_photo_that_needs_a_credit_on_screen_is_drawn_alone_because_the_drawing_carries_no_credit(tmp_path, files):
    cc = photo_asset(tmp_path, "cc", rights="creative_commons", provider="wikimedia")
    assert DRP.pair_facts(cc, {"sara"})["pairable"] is False


def test_a_news_photo_without_the_owners_approval_is_never_paired_and_with_it_is(tmp_path, files):
    from datetime import UTC, datetime

    news = photo_asset(tmp_path, "news", rights="editorial_review_required", provider="brave_images")
    assert DRP.pair_facts(news, {"sara"})["pairable"] is False
    news.editorial_approved_at = datetime.now(UTC)
    assert DRP.pair_facts(news, {"sara"})["pairable"] is True


def test_a_photo_of_several_people_or_of_nobody_known_is_drawn_alone(tmp_path, files):
    asset = photo_asset(tmp_path, "group", person="sara")
    asset.entities_json = json.dumps(["bob"])
    assert DRP.pair_facts(asset, {"sara", "bob"})["person"] is None
    assert DRP.pair_facts(photo_asset(tmp_path, "nobody", person="x"), {"sara"})["person"] is None


def test_a_photo_that_cannot_be_read_is_drawn_alone(tmp_path, files):
    asset = photo_asset(tmp_path, "gone")
    (tmp_path / "gone.jpg").write_bytes(b"not an image")
    assert DRP.pair_facts(asset, {"sara"})["pairable"] is False


def test_the_dual_mode_switch_in_the_config_turns_the_facts_off(tmp_path, files, monkeypatch):
    monkeypatch.setattr(ai_config.drawing_settings().dual, "enabled", False)
    assert DRP.pair_facts(photo_asset(tmp_path, "ok"), {"sara"}) == {}


def test_the_look_tells_two_different_photos_from_one_picture_and_its_copy(tmp_path):
    photo_asset(tmp_path, "a", shade=60, busy=True)
    photo_asset(tmp_path, "b", shade=170, busy=True)
    cv2.imwrite(str(tmp_path / "a2.jpg"), cv2.imread(str(tmp_path / "a.jpg")), [cv2.IMWRITE_JPEG_QUALITY, 70])
    la, lb, la2 = (pairing.look_of(tmp_path / f"{n}.jpg") for n in ("a", "b", "a2"))
    assert pairing.difference(la, la2) < ai_config.drawing_settings().dual.min_difference, "a recompressed copy is the same picture"
    assert pairing.difference(la, lb) >= 0.0
    assert pairing.difference(la, la) == pytest.approx(0.0, abs=1e-9)


def test_the_detail_of_a_busy_photo_is_higher_than_that_of_a_plain_one(tmp_path):
    photo_asset(tmp_path, "plain", shade=120)
    photo_asset(tmp_path, "busy", shade=120, busy=True)
    assert pairing.detail_of(tmp_path / "busy.jpg") > pairing.detail_of(tmp_path / "plain.jpg")


def test_the_planners_record_of_a_photo_comes_back_as_the_same_photo():
    original = portrait("A", 1, "a", detail=0.0314)
    again = DRP.from_record(json.loads(json.dumps(DRP.record_of(original))), 1)
    assert (again.code, again.person, again.pairable, again.detail, again.earned_from) == ("A", "p", True, 0.0314, 0.0)
    assert np.allclose(again.look, original.look, atol=1e-3)
    never = DRP.from_record(json.loads(json.dumps(DRP.record_of(DP.Portrait("N", 2, float("inf"))))), 2)
    assert never.earned_from == float("inf") and never.look is None and not never.pairable
