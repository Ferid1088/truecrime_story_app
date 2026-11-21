"""The covers of a film: the configuration (a theme for every channel, 5 shorts, the platform cover ways marked to_test), the title rules and the avatar's portrait. The covers
themselves are drawn by the three-shape composer (test_cover_triptych.py)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from app.core.ai_config import ai_config
from app.covers import avatar as AV
from app.covers import compose as C

ROOT = Path(__file__).resolve().parents[1]
OUTFIT = ROOT / "data" / "outfits" / "en" / "navyBlazerBeigeChinos" / "en_navyBlazerBeigeChinos_front.png"


def test_the_configuration_has_a_theme_for_every_channel_and_five_shorts():
    cfg = ai_config.covers_settings()
    assert set(cfg.themes) == set(ai_config.channels)
    assert cfg.shorts_per_episode == 5 == len(ai_config.creative_pack.clip_keys)
    assert (cfg.formats["long"].width, cfg.formats["long"].height) == (3840, 2160)
    assert (cfg.formats["short"].width, cfg.formats["short"].height) == (2160, 3840)
    assert (cfg.formats["short"].video_width, cfg.formats["short"].video_height) == (1080, 1920)      # the video and its cover are not the same size
    assert all(t.look and t.prompt for t in cfg.themes.values()) and len({t.signature for t in cfg.themes.values()}) == 9


def test_what_no_upload_has_shown_is_marked_to_test():
    cfg = ai_config.covers_settings()
    assert cfg.safe_zones["status"] == "to_test"
    assert cfg.platforms["instagram_reel"]["cover_status"] == "to_test" and cfg.platforms["facebook_reel"]["cover_status"] == "to_test"
    assert cfg.scene_image["max_images_per_scene"] == 1 and cfg.scene_image["model"] == "gpt-image-2.6-flare" and cfg.scene["source"] == "generated"


def test_a_cover_text_has_eight_to_eighteen_words_and_turkish_capitals_keep_their_dot():
    assert C.title_issues(" ".join(["word"] * 8)) == [] and C.title_issues(" ".join(["word"] * 18)) == []
    assert C.title_issues("Who sent it") and C.title_issues(" ".join(["word"] * 7)) and C.title_issues(" ".join(["word"] * 19)) and C.title_issues("")
    assert C.display_title("Açık kapı", "tr") == "AÇIK KAPI" and C.display_title("izler", "tr") == "İZLER"
    assert C.display_title("دری که باز ماند", "fa") == "دری که باز ماند"


def test_the_host_is_the_largest_face_of_the_studio_image():
    x, y, w, h = AV.host_face(OUTFIT)
    picture = Image.open(OUTFIT)
    assert 0.3 < (x + w / 2) / picture.width < 0.7 and y / picture.height < 0.3        # the walls' small photographs are not him
    crop = AV.portrait(OUTFIT, 0.5, 2.8)
    assert abs(crop.width / crop.height - 0.5) < 0.02 and crop.height <= picture.height


def test_every_cover_module_can_be_imported_first_in_a_fresh_process():
    """The opening stage of a fresh worker loads images first: no cover module may need another one to be imported before it."""
    import os
    import subprocess
    import sys

    env = {**os.environ, "PYTHONPATH": os.getcwd()}
    for module in ("images", "service", "proposals", "triptych", "variants", "compose"):
        done = subprocess.run([sys.executable, "-c", f"import app.covers.{module}"], capture_output=True, text=True, env=env)
        assert done.returncode == 0, f"app.covers.{module} first: {done.stderr[-300:]}"
