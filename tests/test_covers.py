"""The covers: the owner makes them and hands them to the app (owner order 2026-12-10). The configuration of what the app accepts, the host-face detector and the rule that the app generates nothing."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from app.core.ai_config import ai_config
from app.shortform import host_face as HF

ROOT = Path(__file__).resolve().parents[1]
OUTFIT = ROOT / "data" / "outfits" / "en" / "navyBlazerBeigeChinos" / "en_navyBlazerBeigeChinos_front.png"


def test_the_configuration_holds_what_the_app_accepts_as_the_owners_cover():
    supply = ai_config.covers_settings().owner_supply
    assert supply.long.shape == "film" and supply.long.aspect == [16, 9] and (supply.long.min_width, supply.long.min_height) == (1280, 720) and supply.long.max_bytes == 2_000_000
    assert supply.short.shape == "reel" and supply.short.aspect == [9, 16] and supply.short.max_bytes == 8_000_000
    assert supply.accepted_formats == ["JPEG", "PNG"] and len(ai_config.creative_pack.clip_keys) == 2


def test_the_app_holds_no_setting_that_makes_a_cover_or_a_cover_text():
    fields = set(type(ai_config.covers_settings()).model_fields)
    assert not fields & {"themes", "triptych", "title", "avatar", "face_rule", "safe_zones", "formats", "shorts_per_episode"}
    assert "pair_margin" not in type(ai_config.case_naming).model_fields and "cover_max_repeat" not in type(ai_config.case_naming).model_fields
    assert "thumbnail" not in type(ai_config).model_fields and "cover_label" not in type(ai_config.shorts_host_led).model_fields


def test_the_host_is_the_largest_face_of_the_studio_image():
    x, y, w, _h = HF.host_face(OUTFIT)
    picture = Image.open(OUTFIT)
    assert 0.3 < (x + w / 2) / picture.width < 0.7 and y / picture.height < 0.3        # the walls' small photographs are not him


def test_every_cover_module_can_be_imported_first_in_a_fresh_process():
    """The opening stage of a fresh worker loads images first: no cover module may need another one to be imported before it."""
    import os
    import subprocess
    import sys

    env = {**os.environ, "PYTHONPATH": os.getcwd()}
    for module in ("images", "service", "variants", "owner_supply", "api", "text_gate", "title_review_api"):
        done = subprocess.run([sys.executable, "-c", f"import app.covers.{module}"], capture_output=True, text=True, env=env)
        assert done.returncode == 0, f"app.covers.{module} first: {done.stderr[-300:]}"


def test_no_module_of_the_app_generates_a_cover_or_a_cover_text():
    for gone in ("triptych", "photo_gate", "retext", "subject", "proposals", "variants_api", "title_refresh", "compose"):
        assert not (ROOT / "app" / "covers" / f"{gone}.py").exists(), gone
    assert not (ROOT / "app" / "thumbnails").exists() and not (ROOT / "app" / "shortform" / "host_led_cover.py").exists()
