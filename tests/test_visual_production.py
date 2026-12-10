"""Visual engine, production script, critics, render engine and the
one-button documentary pipeline (end to end with scripted models, fake
voice and sound providers, real FFmpeg/OpenCV rendering)."""

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from PIL import Image
from test_blueprint_performance import PACK, SECTIONS, _good, _no_contradiction, _story

from app.core.ai_config import ai_config
from app.db.models import (
    DocumentaryJob,
    FilmOpening,
    ProductionScript,
    StoryVersion,
    VisualAsset,
    VisualPlan,
)
from app.documentary.blueprint import validate_blueprint
from app.documentary.production.critics import apply_fixes, deterministic_checks
from app.documentary.production.script import compose
from app.documentary.visuals import rights as R
from app.documentary.visuals.generated import format_date
from app.documentary.visuals.images import dhash, hamming
from app.documentary.visuals.research import page_images
from app.providers.generation.base import GenerationResult

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg required")


# ---------------------------------------------------------------------------
# rights, research parsing, hashes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "args, status",
    [
        (("wikimedia", "CC BY-SA 4.0"), "creative_commons"),
        (("wikimedia", "Public domain"), "public_domain"),
        (("wikimedia", "CC0"), "public_domain"),
        (("wikimedia", "CC BY-NC 2.0"), "permission_required"),
        (
            ("source_page", None, "https://abc.net.au/x.jpg", "https://abc.net.au/news"),
            "editorial_review_required",
        ),
        (("upload",), "owned"),
        (("generated",), "owned"),
    ],
)
def test_rights_classification(args, status):
    assert R.classify(*args)[0] == status


def test_found_does_not_mean_usable():
    assert R.allowed("editorial_review_required", "preview")
    assert not R.allowed("editorial_review_required", "publish")
    assert not R.allowed("unknown", "preview")
    assert not R.allowed("do_not_use", "preview")


def test_page_images_takes_editorial_pictures_only():
    page = """<html><head>
      <meta property="og:image" content="/img/lead.jpg">
      <meta property="og:title" content="The case">
    </head><body>
      <img src="/static/logo.png" width="900">
      <figure><img data-src="https://cdn.x/photo2.jpg" alt="alt text">
        <figcaption>The house in <b>2007</b>.</figcaption></figure>
      <img src="/tiny.jpg" width="40">
      <img src="/wide.jpg" width="800" alt="A wide picture">
    </body></html>"""
    imgs = page_images(page, "https://news.example/story")
    assert [i["url"] for i in imgs] == [
        "https://news.example/img/lead.jpg",
        "https://cdn.x/photo2.jpg",
        "https://news.example/wide.jpg",
    ]
    assert imgs[1]["caption"] == "The house in 2007 ."


def test_dhash_finds_near_duplicates():
    a = Image.linear_gradient("L").rotate(90).resize((300, 200)).convert("RGB")
    b = a.resize((600, 400))
    c = a.transpose(Image.FLIP_LEFT_RIGHT)
    assert hamming(dhash(a), dhash(b)) <= 6
    assert hamming(dhash(a), dhash(c)) > 20


@pytest.mark.parametrize(
    "lang, text, out",
    [
        ("en", "16 July 2007", "16 July 2007"),
        ("de", "July 16, 2007", "16. Juli 2007"),
        ("fa", "16 July 2007", "۱۶ ژوئیه ۲۰۰۷"),
        ("ar", "May 2006", "مايو 2006"),
        ("de", "early June 2007", None),
        ("es", "16 July 2007", "16 de julio de 2007"),
        ("es", "May 2006", "mayo de 2006"),
        ("pt", "16 July 2007", "16 de julho de 2007"),
        ("it", "16 July 2007", "16 luglio 2007"),
        ("fr", "1 November 2007", "1er novembre 2007"),
        ("fr", "13 November 2007", "13 novembre 2007"),
        ("tr", "16 July 2007", "16 Temmuz 2007"),
        ("tr", "early June 2007", None),
    ],
)
def test_dates_are_formatted_per_language_deterministically(lang, text, out):
    assert format_date(text, lang) == out


# ---------------------------------------------------------------------------
# requirements planner validation
# ---------------------------------------------------------------------------


class _Src:
    def __init__(self, id, raw_text):
        self.id, self.raw_text = id, raw_text


def _pack():
    return {
        "facts": [
            {
                "id": "F001",
                "claim": "Police said the note was 'a mystery within a mystery' in 2007.",
                "supporting_text": "The detective said: The house was left spotless and quiet.",
            },
        ],
        "timeline": [{"id": "T001", "event_date": "2007-07-16", "claim": "x"}],
    }


def _bp():
    return validate_blueprint(_good(), SECTIONS, PACK)[0]


# ---------------------------------------------------------------------------
# reveal firewall, matching, director validation, motion
# ---------------------------------------------------------------------------


# a fixed approval time: golden snapshots must not depend on the clock
APPROVED_AT = datetime(2026, 1, 1, tzinfo=UTC)

def _asset(code, **kw):
    base = dict(
        asset_code=code,
        asset_type="photo",
        asset_role="evidence",
        verification_status="verified",
        rights_status="editorial_review_required",
        editorial_approved_by="test",
        editorial_approved_at=APPROVED_AT,
        local_path="x.jpg",
        entities_json='["the_house"]',
        reveals_json="[]",
        quality_score=0.8,
        title=None,
        caption=None,
        description=None,
        id=int(code[-2:]),
    )
    base.update(kw)
    return VisualAsset(**base)


# ---------------------------------------------------------------------------
# production script composition
# ---------------------------------------------------------------------------


def _manifest():
    words = [
        {"word": w, "start": i * 0.5, "end": i * 0.5 + 0.4}
        for i, w in enumerate(("In May 2006 they left. " * 20).split())
    ]
    return {
        "duration_seconds": 60.0,
        "files": {"narration_wav": "n.wav"},
        "timeline": {
            "beats": [
                {"beat_id": "B01", "start": 0.0, "end": 19.0},
                {"beat_id": "B02", "start": 20.0, "end": 40.0},
                {"beat_id": "B03", "start": 41.0, "end": 59.0},
            ],
            "blocks": [
                {"block_id": "b1", "start": 0, "end": 19, "pause_after_kind": "breath"},
                {"block_id": "b2", "start": 20, "end": 59, "pause_after_kind": "end"},
            ],
            "words": words,
        },
    }


def test_compose_timeline_from_real_audio():
    assets = {
        "VIS_000001": _asset(
            "VIS_000001",
            rights_status="creative_commons",
            credit="Jane / Wikimedia Commons",
            width=800,
            height=600,
        ),
        "VIS_000002": _asset("VIS_000002", asset_role="illustration", width=800, height=600),
    }
    plan = {
        "beats": [
            {
                "beat_id": "B01",
                "shots": [
                    {
                        "command": "NEW_IMAGE",
                        "asset_id": "VIS_000001",
                        "share": 0.5,
                        "motion": "SLOW_PUSH",
                    },
                    {
                        "command": "SHOW_DATE",
                        "share": 0.5,
                        "overlay": {"kind": "date", "text_en": "May 2006"},
                    },
                ],
            },
            {
                "beat_id": "B02",
                "shots": [
                    {
                        "command": "ATMOSPHERIC_BROLL",
                        "asset_id": "VIS_000002",
                        "share": 1.0,
                        "label": "illustration",
                        "motion": "PAN_LEFT",
                    }
                ],
            },
            {"beat_id": "B03", "shots": [{"command": "BLACK_SCREEN", "share": 1.0}]},
        ]
    }
    texts = {"date|May 2006": "Mai 2006"}
    s = compose(_manifest(), plan, assets, texts, "de")
    shots = s["shots"]
    # no picture twice: with nothing new to show, the picture on screen
    # stays, and the black beat becomes a short pause at its end (never
    # 20 s of black, never a return of an earlier picture)
    # (no picture is held longer than motion.max_picture_seconds: what is left of the hold is a bare moment)
    assert [x["kind"] for x in shots] == ["image", "image", "black"]
    assert shots[0]["start"] == 0 and shots[0]["end"] == 20.0  # date extends the image
    assert shots[1]["asset_id"] == "VIS_000002" and shots[1]["start"] == 20.0
    assert shots[1]["end"] - shots[1]["start"] == pytest.approx(ai_config.motion.max_picture_seconds)
    assert "no picture twice" in shots[1]["held_reason"]
    # what the limit cut and the black pause at the end are one black stretch: a gap the pencil drawing fills the screen of
    assert shots[2].get("bare") is True and shots[2]["start"] == pytest.approx(shots[1]["end"]) and shots[2]["end"] == 60.0
    # credits and the illustration label follow the final cut
    creds = [o for o in s["overlays"] if o["kind"] == "credit"]
    assert [(o["start"], o["end"]) for o in creds] == [(0.0, 20.0)]
    assert [(o["start"], o["end"]) for o in s["overlays"] if o["kind"] == "label"] == [
        (20.0, shots[1]["end"])
    ]
    assert shots[0]["transition_in"] == "FADE_BLACK"
    kinds = {o["kind"]: o for o in s["overlays"]}
    assert kinds["date"]["text"] == "Mai 2006"
    # the date appears when the narration says the year (word 2 at 1.0 s... in B01 half)
    assert kinds["date"]["start"] == pytest.approx(0.8)
    assert kinds["label"]["text"] == "Symbolbild"
    assert kinds["credit"]["text"] == "Jane / Wikimedia Commons"
    assert s["credits"] == ["Jane / Wikimedia Commons"]
    assert s["silences"] == [{"start": 19.0, "duration": 1.0, "kind": "breath"}]
    assert all(
        len(x["text"]) <= ai_config.render.subtitle_max_chars * 2 + 10 for x in s["subtitles"]
    )


def test_compose_folds_flash_cuts_and_swaps_long_holds():
    assets = {f"VIS_00000{i}": _asset(f"VIS_00000{i}", width=800, height=600) for i in (1, 2, 3)}
    m = _manifest()
    m["timeline"]["beats"] = [{"beat_id": "B01", "start": 0.0, "end": 60.0}]
    plan = {
        "candidates": {"B01": ["VIS_000001", "VIS_000002", "VIS_000003"]},
        "beats": [
            {
                "beat_id": "B01",
                "shots": [
                    {"command": "NEW_IMAGE", "asset_id": "VIS_000001", "share": 0.04},
                    {"command": "NEW_IMAGE", "asset_id": "VIS_000002", "share": 0.96},
                ],
            }
        ],
    }
    s = compose(m, plan, assets, {}, "en")
    # the 2.4 s opening flash cut is folded into the next picture
    assert s["shots"][0]["asset_id"] == "VIS_000002" and s["shots"][0]["start"] == 0.0
    # a 60 s still becomes a sequence of the beat's pictures — each picture
    # once; when they are all shown, the last one stays
    shots = [x for x in s["shots"] if x["kind"] == "image"]
    assert [x["asset_id"] for x in shots] == ["VIS_000002", "VIS_000001", "VIS_000003"]
    assert "no picture twice" in shots[-1]["held_reason"]
    assert shots[-1]["end"] - shots[-1]["start"] <= ai_config.motion.max_picture_seconds + 1e-6
    assert s["shots"][-1]["end"] == 60.0 and s["shots"][-1]["kind"] == "black", "what the limit cuts is a bare moment"
    assert all(x["command"] == "NEW_IMAGE" for x in shots[1:])
    # (a cut may move up to 4 s to land where a sentence begins)
    assert all(
        x["end"] - x["start"] <= ai_config.motion.max_still_seconds + 4.01 for x in shots[:-1]
    )


# ---------------------------------------------------------------------------
# critics
# ---------------------------------------------------------------------------


def test_deterministic_checks_and_targeted_fixes():
    illus = _asset("VIS_000009", asset_role="illustration")
    shots = [
        {
            "index": i,
            "kind": "image",
            "start": i * 10.0,
            "end": i * 10.0 + 10,
            "motion": "SLOW_PUSH",
            "transition_in": "CROSSFADE",
            "asset_id": "VIS_000009" if i == 4 else f"VIS_00000{i}",
            "alternatives": [{"asset_id": "VIS_000007", "path": "p7.jpg", "kind": "image"}],
        }
        for i in range(5)
    ]
    script = {"duration": 50.0, "shots": shots, "overlays": [], "music": []}
    rep = deterministic_checks(script, {"VIS_000009": illus})
    checks = {i["check"] for i in rep["issues"]}
    assert {"repetition", "honesty"} <= checks and rep["high"] == 1
    done = apply_fixes(
        script,
        [
            {"shot": 3, "severity": "high", "fix": "change_motion", "fix_detail": "pan_left"},
            {"shot": 3, "severity": "high", "fix": "black"},  # one fix per shot
            {"shot": 1, "severity": "medium", "fix": "replace_picture"},
            {"shot": 2, "severity": "low", "fix": "black"},  # low: ignored
            {"shot": 4, "severity": "medium", "fix": "keep_previous"},
        ],
    )
    assert [d["fix"] for d in done] == ["replace_picture", "change_motion", "keep_previous"]
    assert script["shots"][1]["asset_id"] == "VIS_000007"
    assert script["shots"][3]["motion"] == "PAN_LEFT" and script["shots"][3]["end"] == 50.0
    assert [s["index"] for s in script["shots"]] == [0, 1, 2, 3]


# ---------------------------------------------------------------------------
# render engine
# ---------------------------------------------------------------------------


def _jpg(path: Path, size=(800, 500), color=(120, 90, 60)):
    img = Image.new("RGB", size, color)
    for x in range(0, size[0], 40):
        Image.Image.paste(img, (200, 200, 200), (x, 0, x + 4, size[1]))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "JPEG")
    return path


@needs_ffmpeg
def test_render_engine_produces_mp4_with_audio_and_subtitles(tmp_path):
    from app.documentary.render.engine import VideoRenderer

    a = _jpg(tmp_path / "a.jpg")
    b = _jpg(tmp_path / "b.jpg", (400, 700), (40, 80, 120))  # portrait: blurred fill
    wav = tmp_path / "doc.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=300:duration=6",
            str(wav),
        ],
        check=True,
    )
    script = {
        "language": "fa",
        "duration": 6.0,
        "audio": {"path": str(wav)},
        "shots": [
            {
                "index": 0,
                "start": 0,
                "end": 2.5,
                "kind": "image",
                "path": str(a),
                "width": 800,
                "height": 500,
                "motion": "SLOW_PUSH",
                "transition_in": "FADE_BLACK",
            },
            {
                "index": 1,
                "start": 2.5,
                "end": 4.5,
                "kind": "image",
                "path": str(b),
                "width": 400,
                "height": 700,
                "motion": "SUBTLE_2_5D",
                "transition_in": "CROSSFADE",
            },
            {
                "index": 2,
                "start": 4.5,
                "end": 6.0,
                "kind": "black",
                "motion": "NONE",
                "transition_in": "CROSSFADE",
            },
        ],
        "overlays": [
            {"kind": "place", "text": "تپه‌ها", "start": 4.6, "end": 5.9},
            {"kind": "label", "text": "تصویر نمادین", "start": 2.5, "end": 4.5},
        ],
        "subtitles": [{"start": 0.2, "end": 2.0, "text": "صبح بود."}],
    }
    out = tmp_path / "out.mp4"
    info = VideoRenderer(320, 180).render(script, out)
    assert out.exists() and info["frames"] == 6 * ai_config.render.fps
    streams = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type",
            "-of",
            "csv=p=0",
            str(out),
        ],
        capture_output=True,
        text=True,
    ).stdout.split()
    assert streams == ["video", "audio", "subtitle"]
    assert Path(info["srt"]).read_text(encoding="utf-8").startswith("1\n00:00:00,200 --> ")


# ---------------------------------------------------------------------------
# the whole pipeline, one button
# ---------------------------------------------------------------------------


class PipelineGen:
    """Every model role scripted; delegates spoken roles to SpokenGen."""

    def __init__(self):
        from test_spoken_audio import SpokenGen

        self.spoken = SpokenGen()
        self.roles: list[str] = []

    def is_configured(self):
        return True

    async def provider_status(self):
        return {"provider": "fake", "role": "generation", "configured": True,
                "reachable": True, "authorized": True, "models_available": [],
                "models_missing": [], "status": "ok"}

    @staticmethod
    def _res(role):
        return GenerationResult(text="{}", model=f"m/{role}", provider="fake")

    async def generate_text(self, role, system, user, images=None, *, prefix=None, cache_key=None):
        from mock_payload import generation_request_payload, provider_request, request_language

        fingerprint = provider_request(
            "generation",
            role,
            request_language(user, system),
            "generation.text",
            request=generation_request_payload(role, system, user, images),
        )
        self.roles.append(role)
        result = await self.spoken.generate_text(role, system, user, prefix=prefix, cache_key=cache_key)
        result.text += f"\n\n[MOCK_REQUEST_SHA256:{fingerprint}]"
        return result

    async def generate_structured(self, role, system, user, images=None, *, prefix=None, cache_key=None):
        from mock_payload import generation_request_payload, provider_request, request_language

        fingerprint = provider_request(
            "generation",
            role,
            request_language(user, system),
            "generation.structured",
            request=generation_request_payload(role, system, user, images),
        )
        self.roles.append(role)
        if role == "spoken_reviewer":
            data, result = await self.spoken.generate_structured(role, system, user, prefix=prefix, cache_key=cache_key)
            data["_mock_request_sha256"] = fingerprint
            return data, result
        if role == "fact_extractor":
            payload = json.loads(user)
            return {
                "facts": [
                    {
                        "claim": f"Research report {index + 1} documents farmhouse evidence.",
                        "category": "evidence",
                        "confidence": 0.9,
                        "source_ids": [source["id"]] if source.get("id") else [],
                        "disputed": False,
                        "event_date": None,
                        "original_language": "en",
                        "narrative_value": "scene_detail",
                        "evidence_strength": "strong_secondary",
                        "supporting_text": source.get("text") or source.get("summary"),
                        "chunk_ids": [],
                        "quote_status": "paraphrase",
                        "people": [],
                        "locations": ["Nannup"],
                    }
                    for index, source in enumerate(payload.get("sources") or [])
                ],
                "_mock_request_sha256": fingerprint,
            }, self._res(role)
        if role == "case_naming_agent":
            language = {
                "English": "en", "German": "de", "Persian (Farsi)": "fa", "Arabic": "ar",
            }[json.loads(user)["language"]]
            prefixes = {
                "en": "The Farmhouse Signal",
                "de": "Das Farmhaus-Signal",
                "fa": "نشانه خانه روستایی",
                "ar": "إشارة البيت الريفي",
            }
            count = json.loads(user)["count"]
            return {
                "editorial_concept": "the evidence left behind",
                "candidates": [
                    {"title": f"{prefixes[language]} {i}", "angle": "evidence",
                     "scores": {"clarity": 0.8, "specificity": 0.8, "memorability": 0.8, "curiosity": 0.8, "documentary_tone": 0.8, "sensationalism_risk": 0.1, "spoiler_risk": 0.1,
                                "epistemic_risk": 0.1, "native_quality": 0.9, "literal_translation": False, "reason": "ok"}}
                    for i in range(1, count + 1)
                ],
                "_mock_request_sha256": fingerprint,
            }, self._res(role)
        if role == "timeline_builder":
            return {"timeline": [], "_mock_request_sha256": fingerprint}, self._res(role)
        if role == "contradiction_analyzer":
            return {"contradictions": [], "_mock_request_sha256": fingerprint}, self._res(role)
        if role == "narrative_director":
            data, result = _no_contradiction(_good()), self._res(role)
            data["_mock_request_sha256"] = fingerprint
            return data, result
        if role.startswith("host_"):
            from test_host import HostGen

            self.__dict__.setdefault("host", HostGen())
            data, result = await self.host.generate_structured(role, system, user)
            data["_mock_request_sha256"] = fingerprint
            return data, result
        if role == "audio_director":
            from test_spoken_audio import _good_plan

            data, result = _good_plan(), self._res(role)
            data["_mock_request_sha256"] = fingerprint
            return data, result
        if role == "mvp_needs_planner":
            data = json.loads(user)
            beats = [
                {
                    "beat_id": b["beat_id"],
                    "requirements": [{"entity": "the_house", "function": "orientation",
                                      "role_needed": "evidence", "priority": "high",
                                      "acceptable_roles": ["evidence", "context"]}],
                    "map_place": None, "date_text": None, "quote": None, "document": None,
                }
                for b in data["beats"]
            ]
            return {
                "entities": [{"key": "the_house", "type": "building", "name": "The farmhouse",
                              "search_queries": ["farmhouse"]}],
                "beats": beats,
                "_mock_request_sha256": fingerprint,
            }, self._res(role)
        if role in ("mvp_candidate_verifier", "mvp_second_verifier"):
            assert images and images[0].startswith("data:image/jpeg;base64,")
            return {
                "depicts": "The farmhouse", "subject_type": "building",
                "matches": [{"entity": "the_house", "relation": "exact", "signal": "caption names the farmhouse", "reason": "the farmhouse"}],
                "overlays": {"watermark": False, "burned_text": False, "logo": False},
                "ethics": {"concern": "ok", "graphic": False, "minor": False,
                           "victim_identifiable": False},
                "scene_fit": "good", "quality": 0.8, "reveals": [], "confidence": 0.9,
                "_mock_request_sha256": fingerprint,
            }, self._res(role)
        if role == "mvp_query_planner":
            return {"queries": [], "stop_reason": "nothing new to try",
                    "_mock_request_sha256": fingerprint}, self._res(role)
        if role == "mvp_scene_director":
            data = json.loads(user)
            pool = [i["asset"] for i in data["pool"]]
            return {"assignments": [{"slot": s["slot"], "asset": pool[s["slot"]] if s["slot"] < len(pool) else None,
                                     "why": "scripted"} for s in data["slots"]],
                    "_mock_request_sha256": fingerprint}, self._res(role)
        if role == "voice_performance_director":
            if "INPUT:\n" not in user:
                data = json.loads(user)
                return {
                    "incident_beat": "B02",
                    "beats": [
                        {"beat_id": b["beat_id"], "level": 1, "peak": 2} for b in data["beats"]
                    ],
                    "_mock_request_sha256": fingerprint,
                }, self._res(role)
            data = json.loads(user.split("INPUT:\n", 1)[1])
            return {
                "sentences": [
                    {"i": x["i"], "level": b["arc_level"], "tts": f"[slowly] {x['text']}"}
                    for b in data["beats"]
                    for x in b["sentences"]
                ],
                "_mock_request_sha256": fingerprint,
            }, self._res(role)
        if role == "overlay_localizer":
            data = json.loads(user)
            return {
                "texts": {k: f"{v} ({data['language']})" for k, v in data["texts"].items()},
                "_mock_request_sha256": fingerprint,
            }, self._res(role)
        if role == "chapter_writer":
            data = json.loads(user)
            langs = data.get("languages") or [data["language"]]
            if os.environ.get("SOUNDNESS_CHAPTER_PAYLOAD") == "1":
                # A top-level _mock_request_sha256 is discarded by
                # ChapterWriter._parse. Carry the COMPLETE hash in valid,
                # consumed text fields for the soundness proof (46 chars).
                import base64

                token = base64.urlsafe_b64encode(bytes.fromhex(fingerprint)).decode().rstrip("=")
                return {
                    "film_title": {lg: f"{lg}:{token}" for lg in langs},
                    "chapters": [
                        {"act_id": c["act_id"], "title": {lg: f"{lg}:{token}" for lg in langs}}
                        for c in data["chapters"]
                    ],
                    "events": [
                        {"id": e["id"], "label": {lg: f"{lg}:{token}" for lg in langs}}
                        for e in data["events"]
                    ],
                }, self._res(role)
            return {
                "film_title": {lg: f"The farmhouse ({lg})" for lg in langs},
                "chapters": [
                    {
                        "act_id": c["act_id"],
                        "title": {lg: f"Part {c['number']} ({lg})" for lg in langs},
                    }
                    for c in data["chapters"]
                ],
                "events": [
                    {"id": e["id"], "label": {lg: f"Event {e['id']} ({lg})" for lg in langs}}
                    for e in data["events"]
                ],
                "_mock_request_sha256": fingerprint,
            }, self._res(role)
        if role == "chapter_auditor":
            data = json.loads(user)
            self.cards_audited = sorted(data["texts"])
            return {
                "verdicts": [{"key": k, "ok": True} for k in data["texts"]],
                "_mock_request_sha256": fingerprint,
            }, self._res(role)
        if role == "opening_director":
            return {"candidates": [{"text": "A door stood open that night.", "kind": "moment", "why": "w"}, {"text": "Nobody heard a single sound.", "kind": "moment", "why": "w"}],
                    "chosen": 0, "context": "Something in that house was wrong. Very wrong. The people who lived there told two different stories about the same hours.",
                    "music": {"mood": "tension", "prompt": "slow low drone"}, "scenes": OPENING_SCENES, "_mock_request_sha256": fingerprint}, self._res(role)
        if role == "opening_native_writer":
            return {"hook": "A door stood open that night.", "context": "Something in that house was wrong. Very wrong. The people who lived there told two different stories about the same hours.",
                    "_mock_request_sha256": fingerprint}, self._res(role)
        if role.endswith("_critic"):
            return {
                "score": 80,
                "problems": [],
                "summary": "fine",
                "_mock_request_sha256": fingerprint,
            }, self._res(role)
        raise AssertionError(f"unexpected role {role}")


# the two symbolic scenes the opening block's director must give (config opening_block.pictures.count)
OPENING_SCENES = ["A brick house at night in snow with its garage door standing wide open and a warm beam on the driveway.",
                  "A long empty hallway in a quiet house at night with one bedroom door ajar and a faint cool glow at its end."]

ORIGINAL_STAGE_ATTENTION = __import__("app.documentary.mvp.pipeline", fromlist=["stage_owner_attention"]).stage_owner_attention
from app.documentary.mvp import visual_gate as VG  # noqa: E402

ORIGINAL_GUARD = VG.guard


@pytest.fixture(autouse=True)
def the_owner_has_reviewed(monkeypatch):
    """These runs go through the whole film: the owner's review (which always stops a run once) is taken as done. The test
    of the stop itself puts the real gate back."""
    from app.documentary.mvp import pipeline as MVP

    monkeypatch.setattr(MVP, "stage_owner_attention", lambda db, plan, language: None)

    async def portraits_ready(*args, **kw):
        return {"portraits": 1, "usable": 1, "gaps_checked": 0}

    monkeypatch.setattr(MVP, "stage_portraits_ready", portraits_ready)       # (tested on its own)
    monkeypatch.setattr("app.documentary.drawing.script.build", lambda *args, **kw: {"segments": [], "portraits": {}})
    async def no_outro(db, script, *args, **kw):
        return script

    monkeypatch.setattr("app.documentary.production.outro.apply", no_outro)     # (tested on its own)


@pytest.fixture
def documentary_env(tmp_path, monkeypatch):
    from test_spoken_audio import FakeSound
    from test_voice_render import FakeASR, FakeTTS

    from app.documentary.mvp import pipeline as MVP

    # the owner's approval of the case's pictures is tested on its own (test_visual_gate) and once through the whole run (test_one_button_pipeline_pilot_end_to_end); a run that
    # is about something else is taken as approved. (Not an autouse fixture: this module is a plugin of test_input_sensitive_mocks, and an autouse fixture would reach every test.)
    monkeypatch.setattr(VG, "guard", lambda db, case_id, language: None)
    # the owner's picture review is tested on its own (test_one_button_pipeline_pilot_end_to_end); the other
    # films here are small fixtures whose few empty moments are not what they test
    monkeypatch.setattr(MVP, "stage_complete", lambda plan_row, language, reviews=0: {"gaps": 0})

    from app.documentary.music import DocumentaryMixer, MusicLibrary
    from app.documentary.voice_render import VoiceRenderer

    run_root = Path(os.environ.get("SOUNDNESS_RUN_ROOT", str(tmp_path)))
    # All provider fakes must see the same canonical run-root contract even
    # when the caller did not preconfigure SOUNDNESS_RUN_ROOT; otherwise the
    # absolute pytest temp prefix becomes part of request fingerprints.
    monkeypatch.setenv("SOUNDNESS_RUN_ROOT", str(run_root))
    if os.environ.get("SOUNDNESS_NAMING_ENABLED") == "1":
        monkeypatch.setattr(ai_config.case_naming, "generate_in_pipeline", True)
    if os.environ.get("SOUNDNESS_FROM_ZERO") == "1":
        from mock_payload import provider_request

        from app.providers.base import ProviderJob

        class MockResearchProvider:
            name = "truecrime"

            def __init__(self):
                self.jobs = {}

            def is_configured(self):
                return True

            async def check_health(self):
                return True

            async def start_case_research(self, case_title, language,
                                          objective=None, research_languages=None,
                                          context=None):
                request_hash = provider_request(
                    "search_fetch", "research", language, "research.case",
                    case_title=case_title, language=language,
                    objective=objective, research_languages=research_languages,
                    context=context,
                )
                external_id = f"mock-research-{len(self.jobs) + 1}"
                extra_titles = [
                    "Witness chronology", "Property records", "Search log",
                    "Archive memorandum", "Municipal filing", "Interview transcript",
                    "Court docket", "Survey notebook", "Library clipping",
                    "Ranger journal", "Census ledger", "Transport manifest",
                ]
                extra_publishers = [
                    "North Archive", "Civic Records", "Search Bureau",
                    "Historical Ledger", "Municipal Registry", "Field Notes",
                    "County Court", "Land Survey", "Public Library",
                    "Park Service", "Census Office", "Transit Authority",
                ]
                self.jobs[external_id] = {
                    "case": {"summary": "A mocked research report for the farmhouse."},
                    "queries": [
                        {
                            "language": language or "en", "query": f"{case_title} farmhouse",
                            "purpose": "case evidence", "priority": "high", "round": 1,
                        },
                        {
                            "language": language or "en", "query": f"{case_title} investigation",
                            "purpose": "independent corroboration", "priority": "high", "round": 1,
                        },
                    ] + [
                        {
                            "language": language or "en",
                            "query": f"{case_title} corroboration {i}",
                            "purpose": "independent corroboration",
                            "priority": "normal", "round": 1,
                        }
                        for i in range(2, 8)
                    ],
                    "results": [
                        {
                            "query_idx": 0, "url": "https://research.example/farmhouse",
                            "canonical_url": "research.example/farmhouse",
                            "title": "Farmhouse evidence report", "snippet": "A primary report.",
                            "rank": 1, "accepted": True, "result_language": "en",
                            "relevance": 0.95, "credibility": 0.9, "novelty": 0.8,
                            "fetch_status": "ok", "_result_idx": 0,
                        },
                        {
                            "query_idx": 1, "url": "https://archive.example/investigation",
                            "canonical_url": "archive.example/investigation",
                            "title": "Investigation archive report", "snippet": "An independent report.",
                            "rank": 1, "accepted": True, "result_language": "en",
                            "relevance": 0.9, "credibility": 0.85, "novelty": 0.75,
                            "fetch_status": "ok", "_result_idx": 1,
                        },
                    ] + [
                        {
                            "query_idx": i,
                            "url": f"https://archive.example/report-{i}",
                            "canonical_url": f"archive.example/report-{i}",
                            "title": extra_titles[i - 2],
                            "snippet": "An independent report.", "rank": 1,
                            "accepted": True, "result_language": "en",
                            "relevance": 0.85, "credibility": 0.8, "novelty": 0.7,
                            "fetch_status": "ok", "_result_idx": i,
                        }
                        for i in range(2, 8)
                    ],
                    "sources": [
                        {
                            "url": "https://research.example/farmhouse",
                            "title": "Farmhouse evidence report",
                            "summary": "A mocked research report for the farmhouse.",
                            "full_text": "The farmhouse evidence was documented in the report.",
                            "full_text_available": True, "content_status": "full_text",
                            "source_type": "article", "language": "en",
                            "publisher": "Mock Research", "source_family": "farmhouse-report",
                            "_result_idx": 0,
                        },
                        {
                            "url": "https://archive.example/investigation",
                            "title": "Investigation archive report",
                            "summary": "An independent report about the investigation.",
                            "full_text": "The investigation archive records a separate line of evidence.",
                            "full_text_available": True, "content_status": "full_text",
                            "source_type": "article", "language": "en",
                            "publisher": "Archive Research", "source_family": "investigation-report",
                            "_result_idx": 1,
                        },
                    ] + [
                        {
                            "url": f"https://archive.example/report-{i}",
                            "title": extra_titles[i - 2],
                            "summary": "An independent report.",
                            "full_text": f"The archive records a separate line of evidence {i}.",
                            "full_text_available": True, "content_status": "full_text",
                            "source_type": "article", "language": "en",
                            "publisher": extra_publishers[i - 2],
                            "source_family": f"investigation-report-{i}",
                            "_result_idx": i,
                        }
                        for i in range(2, 8)
                    ],
                    "possible_facts": [], "possible_contradictions": [],
                    "_telemetry": {"calls": 1, "searches": 1, "fetches": 1},
                    "request_hash": request_hash,
                }
                return external_id

            async def poll(self, external_id):
                return ProviderJob(
                    external_id=external_id, status="completed", result=self.jobs[external_id]
                )

        research_provider = MockResearchProvider()
        monkeypatch.setattr("app.providers.get_research_provider", lambda: research_provider)
        monkeypatch.setattr(
            "app.services.research_jobs.get_research_provider", lambda: research_provider
        )
        monkeypatch.setattr(ai_config.documentary, "video_research", False)
        monkeypatch.setattr(ai_config.limits_settings().research_job, "poll_seconds", 0.0)
        from app.db.models import Case, ResearchResult, StoryVersion
        from app.documentary.pipeline.base import StageRunner

        original_stage = StageRunner._stage

        async def seed_researched_master(self, name, fn):
            result = await original_stage(self, name, fn)
            if name == "research":
                case = self.db.get(Case, self.job.case_id)
                # The research rows are produced by the real ingestion stage;
                # this small approved master is only the deterministic handoff
                # needed to exercise the remaining documentary stages.
                sections = [dict(section) for section in SECTIONS]
                research = self.db.query(ResearchResult).order_by(ResearchResult.id.desc()).first()
                assert research is not None
                # Keep the paragraph count unchanged: blueprint validation
                # requires one beat coverage per source paragraph.
                sections[-1]["text"] += f" Research anchor: {research.title}"
                story_text = "\n\n".join(section["text"] for section in sections)
                master = self.db.query(StoryVersion).filter_by(kind="final").first()
                if master is None:
                    master = StoryVersion(
                        case_id=case.id, version=1, kind="final", language="en",
                        approved_by="test", approved_at=APPROVED_AT,
                    )
                    self.db.add(master)
                master.narrative_angle = "{}"
                from app.agents.story import current_evidence_fingerprint

                master.narrative_structure = json.dumps({
                    "evidence_fingerprint": current_evidence_fingerprint(self.db, case.id),
                    "sections": [
                        {**section, "words": len(section["text"].split())}
                        for section in sections
                    ]
                }, ensure_ascii=False)
                master.story_text = story_text
                master.text_hash = __import__("hashlib").sha256(story_text.encode()).hexdigest()
                master.engagement_score = 80.0
                master.status = "ready"
                self.db.commit()
            return result

        # The persistent rerun proof must consume the saved master output. A
        # reseed is valid only while constructing the initial fixture; doing
        # it on a rerun would overwrite an intentional out-of-band edit before
        # the master-story hash gate can observe it.
        if os.environ.get("SOUNDNESS_SEED_MASTER") == "1":
            monkeypatch.setattr(StageRunner, "_stage", seed_researched_master)
    monkeypatch.setattr(ai_config.voice, "work_dir", str(run_root / "audio"))
    monkeypatch.setattr(ai_config.music_library, "dir", str(run_root / "lib"))
    monkeypatch.setattr(ai_config.documentary, "storage_dir", str(run_root / "cases"))
    # Intros are generated media too. Keep them inside this run so concurrent
    # full-pipeline tests cannot race through the shared data/intros cache.
    monkeypatch.setattr(ai_config.chapters, "intro_dir", str(run_root / "intros"))
    monkeypatch.setattr(ai_config.avatar, "enabled", True)  # the host stages only run then
    monkeypatch.setattr(ai_config.render, "width", 320)
    monkeypatch.setattr(ai_config.render, "height", 180)
    gen = PipelineGen()
    gen.research_calls = []
    for mod in (
        "app.agents.blueprint",
        "app.agents.research",
        "app.agents.audio_plan",
        "app.agents.spoken",
        "app.documentary.mvp.needs",
        "app.documentary.mvp.verify",
        "app.documentary.mvp.research",
        "app.documentary.mvp.direct",
        "app.documentary.visuals.generated",
        "app.agents.critics",
        "app.agents.voice_performance",
        "app.agents.host",
        "app.agents.chapters",
        "app.agents.opening",
    ):
        monkeypatch.setattr(f"{mod}.get_generation_provider", lambda: gen, raising=False)
    monkeypatch.setattr("app.providers.generation.get_generation_provider", lambda: gen)
    from tests.factories import DistinctEmbedder
    monkeypatch.setattr("app.agents.research.default_embedder", lambda: DistinctEmbedder())

    async def fake_host_stage(db, case, version, language):
        # the hermetic harness has no HeyGen avatar; the stage's own behaviour is tested in test_mvp_pipeline
        return {"skipped": True, "reason": "no avatar provider in the hermetic harness"}

    monkeypatch.setattr("app.documentary.mvp.pipeline.stage_host", fake_host_stage)
    tts = FakeTTS()
    gen.tts = tts
    # Host scenes resolve their provider dynamically, unlike the production
    # audio module whose VoiceRenderer is replaced below. Keep this entire
    # pipeline hermetic: the fixture promises fake voice and sound providers.
    monkeypatch.setattr("app.providers.voice.get_voice_provider", lambda: tts)
    monkeypatch.setattr(
        "app.documentary.production.audio.VoiceRenderer",
        lambda: VoiceRenderer(provider=tts, asr=FakeASR()),
    )
    # LanguageChain imports VoiceRenderer lazily; patch the provider lookup
    # used by that class rather than relying on a module-level class symbol.
    monkeypatch.setattr("app.documentary.voice_render.get_voice_provider", lambda: tts)
    monkeypatch.setattr("app.documentary.voice_render.get_asr", lambda: FakeASR())
    monkeypatch.setattr(
        "app.documentary.production.audio.DocumentaryMixer",
        lambda: DocumentaryMixer(MusicLibrary(provider=FakeSound())),
    )
    monkeypatch.setattr("app.documentary.opening_media.MusicLibrary", lambda: MusicLibrary(provider=FakeSound()))      # the opening block's music, from the same fake sound provider
    monkeypatch.setattr("app.documentary.opening_music.MusicLibrary", lambda: MusicLibrary(provider=FakeSound()))      # (OpeningMusic builds its own library when it is given none)
    from test_cover_images import FakeImages, good

    monkeypatch.setattr("app.covers.images.APIMasterImageProvider", lambda: FakeImages([good() for _ in range(8)]))      # the opening block's pictures: never the real image model

    async def fake_research(self, db, case, queries, progress=None, found_during="research", **kw):
        from mock_payload import provider_request

        from app.documentary import storage
        from app.documentary.visuals.research import next_asset_code

        assert queries[0]["entity"] == "the_house"
        fingerprint = provider_request(
            "visual_search",
            "research",
            None,
            "visual_search",
            case_id=case.id,
            queries=queries,
            found_during=found_during,
            progress=progress,
            options=kw,
        )
        gen.research_calls.append(found_during)
        for i in range(2):
            code = next_asset_code(db)
            p = _jpg(storage.visuals_dir(case.id) / f"{code}.jpg", color=(90 + i * 40, 80, 70))
            t = _jpg(storage.thumbs_dir(case.id) / f"{code}.jpg", (200, 125))
            db.add(
                VisualAsset(
                    case_id=case.id,
                    asset_code=code,
                    provider="source_page",
                    rights_status="editorial_review_required",
                    editorial_approved_by="test",
                    editorial_approved_at=APPROVED_AT,
                    asset_role="evidence",
                    title=f"The farmhouse {i} [mock:{fingerprint}]",
                    local_path=str(p),
                    thumbnail_path=str(t),
                    width=800,
                    height=500,
                    entities_json='["the_house"]',
                    source_url=f"https://example.test/farmhouse-{i}.jpg",
                    sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
                )
            )
            db.commit()
        return {"added": 2, "request_hash": fingerprint}

    async def fake_geocode(place, client=None, near=None):
        from mock_payload import provider_request

        fingerprint = provider_request(
            "maps",
            "geocode",
            None,
            "geocode",
            place=place,
            client=client,
            near=near,
        )
        return {"lat": -34.15, "lon": 115.67, "display_name": place, "request_hash": fingerprint}

    monkeypatch.setattr("app.agents.visual_research.VisualResearchAgent.run", fake_research)
    monkeypatch.setattr("app.documentary.visuals.generated.MAPS.geocode", fake_geocode)
    return gen


@needs_ffmpeg
@pytest.mark.parametrize("approved", [True, False], ids=["owner_approved_the_pictures", "pictures_not_approved"])
def test_one_button_pipeline_pilot_end_to_end(db_session, documentary_env, isolated_host_history,
                                              monkeypatch, approved):
    from test_host import HostGen
    # this film checks where the chapter card sits: two pictures must not be re-used to hold the break
    for name in ("max_generic_appearances", "max_context_appearances", "max_person_appearances",
                 "max_evidence_appearances"):
        monkeypatch.setattr(f"app.core.ai_config.ai_config.visual_direction.{name}", 1)

    from app.core.ai_config import ai_config
    from app.documentary import jobs as J

    # the blueprint's four short beats cannot hold the real spacing rules or the appearance count of a film
    monkeypatch.setattr(ai_config, "host", ai_config.host.model_copy(update={
        "min_gap_seconds": 0, "min_acts_between": 0, "max_total_share": 0.5,
        "min_appearances": 3, "max_appearances": 3, "short_film_min_appearances": 3}))
    documentary_env.host = HostGen(plans=[{"segments": [
        {"id": "S1", "position": "opening", "role": "opening", "after_act": None, "reason": "r"},
        {"id": "S2", "position": "mid", "role": "transition", "after_act": "B03", "reason": "r"},
        {"id": "S4", "position": "final", "role": "outro", "after_act": None, "reason": "r"}]}])
    case, master = _story(db_session)
    case.resolution_status = "UNSOLVED"  # no public title without a solved/unsolved status
    # an opening left by an earlier test under the same case id would be taken for this film's own
    db_session.query(FilmOpening).filter_by(case_id=case.id).delete()
    db_session.commit()
    from app.documentary.mvp import pipeline as MVP

    monkeypatch.setattr(MVP, "stage_owner_attention", ORIGINAL_STAGE_ATTENTION)
    monkeypatch.setattr(VG, "guard", ORIGINAL_GUARD)            # the real gate: automated validation is not the owner's approval
    job = J.create_job(db_session, case, master, ["en"], "pilot", 80.0, "preview")
    asyncio.run(J.run_job(job.id))
    db_session.expire_all()
    job = db_session.get(DocumentaryJob, job.id)
    first = {s["name"]: s for s in json.loads(job.stages_json)}
    # the owner's one picture approval comes before anything is directed, planned again or rendered; the run asks for it once and stops
    assert job.status == "failed" and VG.WAITING_MARK in job.error, job.error
    assert first["mvp_direct:en"]["status"] != "done" and first["mvp_complete:en"]["status"] != "done"
    assert first["zoom_maps:en"]["status"] != "done" and first["render:en"]["status"] != "done"
    assert "Review pictures" in J.failure_details(job.error)["next_action"]
    if approved:
        VG.approve(db_session, case.id)
    J.prepare_resume(job)
    asyncio.run(J.run_job(job.id))
    db_session.expire_all()
    job = db_session.get(DocumentaryJob, job.id)
    if not approved:
        stopped = {s["name"]: s for s in json.loads(job.stages_json)}
        assert job.status == "failed" and VG.WAITING_MARK in job.error, job.error
        assert stopped["mvp_direct:en"]["status"] != "done" and stopped["render:en"]["status"] != "done"
        return
    stages = {s["name"]: s for s in json.loads(job.stages_json)}
    assert job.status in {"completed", "completed_warnings"}, (job.error, stages)
    assert stages["mvp_direct:en"]["attempts"] == first["mvp_direct:en"]["attempts"] + 1   # direction ran again
    assert "errors" not in json.loads(job.result_json), json.loads(job.result_json)
    assert job.progress == 1.0
    unexpected = {name: (s["status"], s.get("detail")) for name, s in stages.items()
                  if s["status"] not in ("done", "skipped") and not name.startswith(("short_", "mvp_"))}
    assert not unexpected, unexpected
    # the offline fake finds two pictures and the planner approves both for the farmhouse
    assert stages["mvp_research"]["status"] in ("done", "degraded")
    assert stages["mvp_research"]["detail"]["rounds"][0]["new_assets"] == 2
    assert db_session.query(VisualAsset).filter(
        VisualAsset.case_id == case.id, VisualAsset.verification_status == "verified",
        VisualAsset.provider != "generated").count() == 2
    film = stages["film_length"]["detail"]
    assert film["warning"] and set(film["estimated_minutes"]) == {"en"}
    result = json.loads(job.result_json)
    for lang in ("en",):
        r = result["renders"][lang]
        assert Path(r["path"]).exists() or (Path.cwd() / r["path"]).exists()
        ps = db_session.get(ProductionScript, r["production_script_id"])
        script = json.loads(ps.script_json)
        assert script["language"] == lang and ps.status == "rendered"
        assert {s["kind"] for s in script["shots"]} >= {"image"}
        assert json.loads(ps.critique_json)["score"] == 80
        coverage = json.loads(ps.audit_json)
        assert coverage["unapproved_assets"] == [] and "review_ready" in coverage
        assert stages[f"mvp_coverage:{lang}"]["status"] in ("done", "degraded")
        from app.documentary.mvp import review as RV

        review = RV.current(db_session, case.id, lang)
        assert review.state in ("AWAITING_OWNER_REVIEW", "PRODUCING") and review.render_sha256
        # after the cold open the film's title goes in the break, while the channel intro's music plays; the break of this pilot film (6.2 s) is shorter than that, so the card is left out and the script says so
        cards = [x for x in script["shots"] if x["kind"] in ("title", "chapter")]
        assert cards == [] and [x["why"] for x in script["cards_left_out"]] == ["gap of 6.2s is too short for a card"]
        # every render is remembered as a Video with status + YouTube title
        from app.db.models import Video

        video = db_session.get(Video, r["video_id"])
        assert video.production_script_id == ps.id and video.language == lang
        assert video.status_at_production == case.resolution_status
        assert video.youtube_title and r["youtube_title"] == video.youtube_title
        assert ("(Unsolved)" in video.youtube_title) if lang == "en" else video.youtube_title
    ch = stages["chapters"]["detail"]
    assert ch["status"] == "approved" and ch["chapters"] >= 1 and ch["left_out"] == []
    assert "film_title" in documentary_env.cards_audited
    plans = db_session.query(VisualPlan).filter_by(case_id=case.id).all()
    assert {json.loads(p.validation_json)["mvp"].get("language") for p in plans} == {None, "en"}
    vp = next(p for p in plans if json.loads(p.validation_json)["mvp"].get("language") == "en")
    assert vp.status == "planned" and json.loads(vp.plan_json)["mvp"] is True
    # the narrator's performance is planned, and since the owner's decision of 2026-12-05 (voice_performance.audio_tags off) no audio tag reaches the voice
    assert stages["performance:en"]["detail"]["incident_beat"] == "B02"
    assert stages["voice:en"]["detail"]["audio_tags"] is False
    # the on-screen host: one plan, dialogue per language
    assert stages["host_plan"]["detail"]["segments"] == ["S1:opening", "S2:mid@B03", "S3:final"]    # the appearances are numbered S1, S2, ... in film order (the plan above skips S3)
    assert {stages[f"host:{language}"]["detail"]["status"] for language in ("en",)} == {
        "valid"
    }
    requests = documentary_env.tts.requests
    assert requests and not [r for r in requests if "[" in r.text]
    assert all(r.model_id == "eleven_v4" for r in requests)
    # a re-run resumes without new model calls
    roles_before = len(documentary_env.roles)
    job2 = J.create_job(db_session, case, master, ["en"], "pilot", 80.0, "preview")
    asyncio.run(J.run_job(job2.id))
    db_session.expire_all()
    new_roles = documentary_env.roles[roles_before:]
    assert set(new_roles) <= {
        "automation_feel_critic",
        "attention_critic",
        "visual_accuracy_critic",
        "production_critic",
    }
    # the same job resumed after its needs stage was done plans nothing again and still directs
    job = db_session.get(DocumentaryJob, job.id)
    job.status, job.error = "queued", None
    db_session.commit()
    asyncio.run(J.run_job(job.id))
    db_session.expire_all()
    assert db_session.get(DocumentaryJob, job.id).error is None


@needs_ffmpeg
def test_shadow_pipeline_real_job(
    isolated_pipeline_db, db_session, documentary_env, monkeypatch
):
    """The shadow proof uses the real pipeline for one language, with only providers mocked."""
    from app.core.artifact_dependencies import ARTIFACT_DEPENDENCIES, ARTIFACT_SCOPES
    from app.db.models import Artifact, ArtifactDep, MusicTrack, MusicUsage
    from app.documentary import jobs as J
    from app.services.artifact_shadow import registry_consistency
    from app.services.artifacts import ArtifactRegistry
    from app.services.soundness import saved_output_snapshot

    SHADOW_VOLATILE_KEYS = {
        "id",
        "card_id",
        "piece_id",
        "created_at",
        "updated_at",
        "timestamp",
        "started_at",
        "finished_at",
    }

    def strip_ids(value):
        if isinstance(value, dict):
            return {k: strip_ids(v) for k, v in value.items() if k not in SHADOW_VOLATILE_KEYS}
        if isinstance(value, list):
            return [strip_ids(v) for v in value]
        return value

    monkeypatch.setattr("app.db.models.new_case_uid", lambda: "CASE_SOUNDNESS")
    # The soundness run requires every chapter provider response to carry the
    # complete request fingerprint in valid text fields.
    monkeypatch.setenv("SOUNDNESS_CHAPTER_PAYLOAD", "1")
    replay_trace = None
    if os.environ.get("SOUNDNESS_REPLAY"):
        from soundness_replay import install, install_phase5

        from app.db.models import Case, StoryVersion

        replay_trace = (install_phase5 if os.environ.get("SOUNDNESS_PHASE5") == "1" else install)(
            monkeypatch
        )
        case = db_session.query(Case).one()
        master = db_session.query(StoryVersion).filter_by(kind="final").one()
    elif os.environ.get("SOUNDNESS_FROM_ZERO") == "1":
        from app.db.models import Case
        from app.utils import slugify

        case = Case(
            canonical_title="BP SOUNDNESS RESEARCH",
            slug=slugify("BP SOUNDNESS RESEARCH"),
            language="en",
            case_uid="CASE_SOUNDNESS",
        )
        db_session.add(case)
        db_session.commit()
        master = None
    else:
        case, master = _story(db_session, title="BP SOUNDNESS")
    case.case_uid = "CASE_SOUNDNESS"
    db_session.commit()
    case.resolution_status = "UNSOLVED"
    monkeypatch.setattr(ai_config.artifacts, "shadow_mode", True)
    history_before = [
        {
            key: getattr(row, key)
            for key in (
                "track_id",
                "case_id",
                "film_key",
                "production_script_id",
                "language",
                "beat_id",
                "purpose",
                "mood",
                "start",
                "end",
                "why",
                "selection_reason",
            )
        }
        for row in db_session.query(MusicUsage).order_by(MusicUsage.id).all()
    ]
    initial_track_ids = {row.id for row in db_session.query(MusicTrack).all()}

    # The production fixture's normal fake writer is English-only. Keep the
    # real pipeline and replace only its mocked spoken output with target
    # scripts so the real fa/ar language gates and renderers execute.
    real_spoken = documentary_env.spoken.generate_text

    async def target_script(role, system, user, **extra):
        result = await real_spoken(role, system, user, **extra)
        if role == "spoken_writer":
            payload = json.loads(user)
            token = (
                "این ماجرا آرام ادامه یافت"
                if payload.get("language") == "fa"
                else "هذه القضية استمرت بهدوء"
                if payload.get("language") == "ar"
                else None
            )
            if token:
                lines = []
                for line in result.text.splitlines():
                    if line.startswith("[[ACT:"):
                        lines.append(line)
                    else:
                        words = token.split()
                        count = max(1, len(line.split()))
                        generated = [words[i % len(words)] for i in range(count)]
                        sentences = [" ".join(generated[i : i + 4]) for i in range(0, count, 4)]
                        lines.append(". ".join(sentences) + ".")
                result.text = "\n".join(lines)
        return result

    monkeypatch.setattr(documentary_env.spoken, "generate_text", target_script)
    languages = ["en"]       # a documentary job belongs to one language
    from_zero = os.environ.get("SOUNDNESS_FROM_ZERO") == "1"
    job = J.create_job(
        db_session, case, master, languages, "pilot", 80.0, "preview",
        from_zero=from_zero, target_minutes=20.0 if from_zero else None,
    )
    asyncio.run(J.run_job(job.id))
    db_session.expire_all()
    job = db_session.get(DocumentaryJob, job.id)
    if from_zero:
        from app.db.models import StoryVersion

        master = db_session.query(StoryVersion).filter_by(kind="final").one()
    stages = {s["name"]: s for s in json.loads(job.stages_json)}
    assert job.status in {"completed", "completed_warnings"}, (job.error, stages)
    assert "errors" not in json.loads(job.result_json), json.loads(job.result_json)
    result = json.loads(job.result_json)
    assert set(result["renders"]) == set(languages)
    for language in languages:
        script = json.loads(
            db_session.get(
                ProductionScript, result["renders"][language]["production_script_id"]
            ).script_json
        )
        assert script["language"] == language
        assert not any(s.get("kind") == "timeline" for s in script.get("shots") or [])
        assert stages[f"render:{language}"]["status"] == "done"
    # Shorts are a post-film worker and may still be running when the long
    # film's completion assertions execute; exclude those deliberately async
    # artifact types from the long-film shadow invariant.
    per_language = {
        name for name, scope in ARTIFACT_SCOPES.items()
        if scope == "per_language" and name not in {"short_script_captions", "short_render"}
    }
    rows = db_session.query(Artifact).filter(Artifact.stage_job_id == job.id).all()
    counts = {
        language: {row.type: 0 for row in rows if row.language == language}
        for language in languages
    }
    for row in rows:
        if row.language in counts:
            counts[row.language][row.type] += 1
    assert all(per_language <= set(values) for values in counts.values())
    assert all(all(n >= 1 for n in values.values()) for values in counts.values())
    print("FOUR_LANGUAGE_ARTIFACT_COUNTS", json.dumps(counts, sort_keys=True))
    hashes_before = {row.id: row.input_hash for row in rows if row.language in languages}
    assert len(hashes_before) == len([row for row in rows if row.language in languages])
    mismatches = registry_consistency(db_session, job.id)
    print("REGISTRY_MISMATCHES", json.dumps(mismatches, sort_keys=True))
    assert mismatches == []

    snapshot_roots = [
        Path(ai_config.documentary.storage_dir),
        Path(ai_config.voice.work_dir),
        Path(ai_config.music_library.dir),
        Path(ai_config.chapters.intro_dir),
    ]
    snapshot_started = time.perf_counter()
    baseline_snapshot = saved_output_snapshot(db_session, file_roots=snapshot_roots)
    baseline_seconds = time.perf_counter() - snapshot_started
    print("BASELINE_SNAPSHOT_SECONDS", round(baseline_seconds, 3))
    capture_path = os.environ.get("SOUNDNESS_CAPTURE")
    if capture_path:
        Path(capture_path).write_text(
            json.dumps(baseline_snapshot, sort_keys=True, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    # The independent-run proof invokes this test in two fresh processes.
    # Returning here makes each child a single clean full pipeline run; the
    # old same-database resume comparison was not an independent-run test.
    if os.environ.get("SOUNDNESS_CHILD") == "1":
        if replay_trace is not None:
            from soundness_observation import observe

            run_root = Path(os.environ["SOUNDNESS_RUN_ROOT"])
            observation = observe(db_session, run_root)
            observation["executed_stages"], observation["source_applications"] = replay_trace
            Path(os.environ["SOUNDNESS_OBSERVATION"]).write_text(
                json.dumps(observation, sort_keys=True, ensure_ascii=False)
            )
        print(
            "INDEPENDENT_RUN",
            json.dumps(
                {
                    "artifacts": len(baseline_snapshot),
                    "seconds": round(time.perf_counter() - snapshot_started, 3),
                },
                sort_keys=True,
            ),
        )
        return

    def reachable_types(start):
        found = {start}
        changed = True
        while changed:
            changed = False
            for artifact_type, deps in ARTIFACT_DEPENDENCIES.items():
                if artifact_type in {"short_moment_selection", "short_script_captions", "short_render"}:
                    continue
                if artifact_type not in found and set(deps) & found:
                    found.add(artifact_type)
                    changed = True
        return found

    beat_row = next(row for row in rows if row.type == "beats")
    beat_affected = ArtifactRegistry(db_session).invalidate([beat_row.id], "beat text changed")
    assert set(beat_affected) == reachable_types("beats")
    en_timing = next(row for row in rows if row.type == "audio_timing" and row.language == "en")
    en_take = next(
        edge.depends_on_id
        for edge in db_session.query(ArtifactDep)
        .filter(ArtifactDep.artifact_id == en_timing.id)
        .all()
    )
    en_affected = ArtifactRegistry(db_session).invalidate([en_take], "en voice duration changed")
    assert set(en_affected) == {
        "voice_takes",
        "audio_timing",
        "music_cues",
        "captions",
        "production_script",
        "final_render",
    }
    assert all(
        row.language in (None, "en")
        for row in db_session.query(Artifact).filter(
            Artifact.id.in_([item for values in en_affected.values() for item in values])
        )
    )

    # A second full job with shadow disabled must preserve the film JSON once
    # generated IDs and volatile fields are removed.
    first_scripts = {
        language: strip_ids(
            json.loads(
                db_session.get(
                    ProductionScript, result["renders"][language]["production_script_id"]
                ).script_json
            )
        )
        for language in languages
    }
    # Reset the fixture's music-use history to the same declared pre-selection
    # snapshot used by the first run.  Selection reasons are part of the
    # identity comparison; they are no longer excluded.
    db_session.query(MusicUsage).delete(synchronize_session=False)
    db_session.query(MusicTrack).filter(~MusicTrack.id.in_(initial_track_ids)).delete(
        synchronize_session=False
    )
    db_session.add_all([MusicUsage(**row) for row in history_before])
    db_session.commit()
    monkeypatch.setattr(ai_config.artifacts, "shadow_mode", False)
    job_off = J.create_job(db_session, case, master, languages, "pilot", 80.0, "preview")
    asyncio.run(J.run_job(job_off.id))
    db_session.expire_all()
    off_job = db_session.get(DocumentaryJob, job_off.id)
    assert off_job.status in {"completed", "completed_warnings"}, (
        off_job.error,
        json.loads(off_job.stages_json),
    )
    assert "errors" not in json.loads(off_job.result_json), json.loads(off_job.result_json)
    off_result = json.loads(off_job.result_json)
    second_scripts = {
        language: strip_ids(
            json.loads(
                db_session.get(
                    ProductionScript, off_result["renders"][language]["production_script_id"]
                ).script_json
            )
        )
        for language in languages
    }

    def diff_values(left, right, path=""):
        if isinstance(left, dict) and isinstance(right, dict):
            differences = []
            for key in sorted(set(left) | set(right)):
                differences.extend(diff_values(left.get(key), right.get(key), f"{path}.{key}"))
            return differences
        if isinstance(left, list) and isinstance(right, list):
            differences = []
            for index, (l_item, r_item) in enumerate(zip(left, right, strict=False)):
                differences.extend(diff_values(l_item, r_item, f"{path}[{index}]"))
            if len(left) != len(right):
                differences.append(f"{path}: lengths {len(left)} != {len(right)}")
            return differences
        return [] if left == right else [f"{path}: {left!r} != {right!r}"]

    differences = diff_values(first_scripts["en"], second_scripts["en"])
    assert first_scripts == second_scripts, differences[:20]


@needs_ffmpeg
def test_independent_run_determinism(tmp_path):
    """Compare two fresh-process, fresh-DB, fresh-output full runs."""
    from app.services.soundness import saved_request_snapshot

    root = Path(__file__).resolve().parents[1]
    runs = []
    for name in ("independent-run-a", "independent-run-b"):
        run_root = tmp_path / name
        run_root.mkdir()
        snapshot = run_root / "snapshot.json"
        payloads = run_root / "mock-payloads.jsonl"
        env = os.environ.copy()
        env.pop("TC_TEST_DATABASE_URL", None)
        env.update(
            {
                "TC_COPY_DATABASE_URL": f"sqlite:///{run_root / 'pipeline.db'}",
                "SOUNDNESS_CHILD": "1",
                "SOUNDNESS_CHAPTER_PAYLOAD": "1",
                "SOUNDNESS_RUN_ROOT": str(run_root),
                "SOUNDNESS_CAPTURE": str(snapshot),
                "SOUNDNESS_PAYLOAD_LOG": str(payloads),
                "SOUNDNESS_SNAPSHOT_VALUES": str(run_root / "snapshot-values.json"),
                "PYTHONPATH": str(root),
            }
        )
        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                __file__ + "::test_shadow_pipeline_real_job",
            ],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert completed.returncode == 0, completed.stdout + completed.stderr
        runs.append((json.loads(snapshot.read_text()), saved_request_snapshot(payloads)))
    first, second = runs
    assert first[0] == second[0]
    assert first[1] == second[1]
    print(
        "INDEPENDENT_DETERMINISM",
        json.dumps(
            {
                "runs": 2,
                "artifacts": len(first[0]),
                "provider_calls": len(first[1]),
                "snapshot_equal": True,
                "logical_request_snapshot_equal": True,
            },
            sort_keys=True,
        ),
    )


def test_a_job_belongs_to_one_language_so_a_failing_language_cannot_stop_another(db_session):
    from app.documentary import jobs as J

    case, master = _story(db_session)
    with pytest.raises(ValueError, match="one language"):
        J.create_job(db_session, case, master, ["en", "de"], "pilot", 60.0, "preview")
    de = StoryVersion(case_id=case.id, version=2, kind="final", language="de", narrative_angle="{}",
                      story_text="x", status="ready")
    db_session.add(de)
    db_session.commit()
    with pytest.raises(ValueError, match="English final story"):
        J.create_job(db_session, case, de, ["de"], "pilot", 60.0, "preview")
    first = J.create_job(db_session, case, master, ["en"], "pilot", 60.0, "preview")
    second = J.create_job(db_session, case, master, ["de"], "pilot", 60.0, "preview")
    assert first.id != second.id and first.master_version_id == second.master_version_id


def test_a_job_waits_for_the_owner_to_approve_the_final_version(db_session, documentary_env):
    from app.documentary import jobs as J

    case, master = _story(db_session)
    master.approved_at = master.approved_by = None
    db_session.commit()
    job = J.create_job(db_session, case, master, ["en"], "pilot", 60.0, "preview")
    asyncio.run(J.run_job(job.id))
    db_session.expire_all()
    job = db_session.get(DocumentaryJob, job.id)
    stages = {s["name"]: s["status"] for s in json.loads(job.stages_json)}
    assert job.status == "failed" and "not approved yet" in job.error
    assert stages["final_approval"] == "failed" and stages["blueprint"] == "pending"
    assert "Approve the final version" in json.loads(job.result_json)["failure"]["next_action"]


def test_an_adapted_language_passes_final_approval_with_the_english_final(db_session, documentary_env):
    from app.documentary import jobs as J

    case, master = _story(db_session)
    master.approved_at = master.approved_by = None
    db_session.commit()
    job = J.create_job(db_session, case, master, ["de"], "pilot", 60.0, "preview")
    asyncio.run(J.run_job(job.id))
    db_session.expire_all()
    job = db_session.get(DocumentaryJob, job.id)
    assert "not approved yet" in job.error and "must start from" not in job.error


def test_full_film_refuses_short_stories(db_session, documentary_env):
    from app.documentary import jobs as J

    case, master = _story(db_session)
    job = J.create_job(db_session, case, master, ["en"], "full", None, "publish")
    asyncio.run(J.run_job(job.id))
    db_session.expire_all()
    job = db_session.get(DocumentaryJob, job.id)
    assert job.status == "failed" and f"Film length outside {ai_config.documentary.min_film_minutes:g}" in job.error
    stages = {s["name"]: s["status"] for s in json.loads(job.stages_json)}
    assert stages["film_length"] == "failed" and stages["render:en"] == "pending"


def test_a_full_film_of_a_case_the_owner_exempted_is_not_refused_for_being_short(db_session, documentary_env, monkeypatch):
    from app.documentary import jobs as J

    case, master = _story(db_session)
    monkeypatch.setattr(ai_config.documentary, "min_film_exempt_case_ids", [case.id])
    job = J.create_job(db_session, case, master, ["en"], "full", None, "publish")
    asyncio.run(J.run_job(job.id))
    db_session.expire_all()
    stages = {s["name"]: s["status"] for s in json.loads(db_session.get(DocumentaryJob, job.id).stages_json)}
    assert stages["film_length"] != "failed", "the minimum does not apply to this case"


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------


def test_documentary_api(client, db_session, monkeypatch, tmp_path):
    monkeypatch.setattr(ai_config.documentary, "storage_dir", str(tmp_path / "cases"))
    launched = []
    monkeypatch.setattr("app.documentary.jobs.launch", lambda job_id: launched.append(job_id))
    case, master = _story(db_session)
    s = client.get("/api/documentary/settings").json()
    assert s["film_minutes"] == {"min": ai_config.documentary.min_film_minutes, "max": ai_config.documentary.max_film_minutes}
    assert "api_key" not in json.dumps(s).lower()
    ov = client.get(f"/api/cases/{case.id}/documentary").json()
    assert ov["final_version_id"] == master.id and ov["blueprint"] is None
    assert [f["id"] for f in ov["finals"]] == [master.id]
    r = client.post(
        f"/api/cases/{case.id}/documentary/jobs",
        json={"language": "xx", "mode": "pilot", "pilot_seconds": 60},
    )
    assert r.status_code == 422                       # not a supported language
    r = client.post(
        f"/api/cases/{case.id}/documentary/jobs",
        json={"language": "en", "mode": "pilot", "pilot_seconds": 60},
    )
    assert r.status_code == 200, r.text
    job = r.json()
    assert job["languages"] == ["en"] and launched == [job["id"]]
    assert job["final_version_id"] == master.id
    assert job["stages"][0] == {"name": "final_approval", "status": "pending", "detail": None}
    assert job["stages"][1]["name"] == "blueprint"
    again = client.post(f"/api/cases/{case.id}/documentary/jobs", json={"language": "en", "mode": "pilot"})
    assert again.status_code == 409
    assert client.post(f"/api/documentary/jobs/{job['id']}/cancel").json()["status"] == "cancelling"
    # visual library: upload, list, review, file
    img = tmp_path / "up.jpg"
    _jpg(img)
    with open(img, "rb") as fh:
        up = client.post(
            f"/api/cases/{case.id}/visuals/upload",
            files={"file": ("up.jpg", fh, "image/jpeg")},
            data={"title": "Family photo", "role": "evidence", "rights": "owned"},
        )
    assert up.status_code == 200, up.text
    asset = up.json()
    assert asset["rights"] == "owned" and asset["usable_publish"] is True
    lst = client.get(f"/api/cases/{case.id}/visuals?q=family").json()
    assert [a["id"] for a in lst] == [asset["id"]]
    p = client.patch(
        f"/api/visuals/{asset['id']}", json={"verification": "verified", "role": "context"}
    ).json()
    assert p["verification"] == "verified" and p["human_override"] is True
    assert client.patch(f"/api/visuals/{asset['id']}", json={"rights": "stolen"}).status_code == 422
    f = client.get(asset["thumbnail_url"])
    assert f.status_code == 200 and f.headers["content-type"] == "image/jpeg"
    assert client.get(f"/api/cases/{case.id}/documentary/visual-plan").status_code == 404
    assert client.get(f"/api/cases/{case.id}/documentary/production/en").status_code == 404
    music = client.get("/api/documentary/music").json()
    # config cues are imported as variant-1 library tracks
    assert {m["cue_id"] for m in music} >= {"bed_mystery", "sting_reveal"}


def test_a_name_whose_nearest_answer_is_far_is_asked_again_for_the_area_of_the_case(tmp_path, monkeypatch):
    from app.documentary.visuals import maps as MAPS

    monkeypatch.setattr(MAPS, "cache_dir", lambda: tmp_path)
    calls = []
    answers = {
        False: [{"lat": "40.95", "lon": "-72.93", "display_name": "Rocky Point, Suffolk County, New York"}],
        True: [{"lat": "41.69", "lon": "-71.36", "display_name": "Rocky Point, Warwick, Rhode Island"}],
    }

    async def fake_get(client, url, params=None):
        calls.append(params)

        class R:
            @staticmethod
            def json():
                return answers["viewbox" in params]

        return R()

    monkeypatch.setattr(MAPS, "_polite_get", fake_get)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200))) as client:
            return await MAPS.geocode("Rocky Point", client=client, near=(41.70, -71.15))
    got = asyncio.run(run())
    assert got["display_name"].endswith("Rhode Island")
    assert len(calls) == 2 and "viewbox" not in calls[0] and "viewbox" in calls[1]


def test_ambiguous_place_names_resolve_near_the_case(tmp_path, monkeypatch):
    from app.documentary.visuals import maps as MAPS

    monkeypatch.setattr(MAPS, "cache_dir", lambda: tmp_path)
    calls = []

    async def fake_get(client, url, params=None):
        calls.append(params)

        class R:
            @staticmethod
            def json():
                return [
                    {"lat": "51.64", "lon": "11.13", "display_name": "Wilhelmshof, Harzgerode"},
                    {"lat": "52.53", "lon": "11.60", "display_name": "Wilhelmshof, Uchtspringe"},
                ]

        return R()

    monkeypatch.setattr(MAPS, "_polite_get", fake_get)
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200))) as client:
            far = await MAPS.geocode("Wilhelmshof", client=client)
            near = await MAPS.geocode("Wilhelmshof", client=client, near=(52.54, 11.59))
            return far, near
    far, near = asyncio.run(run())
    assert far["display_name"].endswith("Harzgerode")
    assert near["display_name"].endswith("Uchtspringe")
    assert len(calls) == 1 and calls[0]["limit"] == 5  # cached
    # a result that is not that place is no map at all
    async def missing():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200))) as client:
            return await MAPS.geocode("Wilhelmshof 188", client=client)
    assert asyncio.run(missing()) is None


@needs_ffmpeg
def test_a_planning_job_uses_the_narration_of_an_earlier_run_and_ends_with_the_planned_pictures(
        db_session, documentary_env, isolated_host_history, monkeypatch):
    from test_host import HostGen

    from app.core.ai_config import ai_config
    from app.documentary import jobs as J

    monkeypatch.setattr(ai_config, "host", ai_config.host.model_copy(update={
        "min_gap_seconds": 0, "min_acts_between": 0, "max_total_share": 0.5}))
    documentary_env.host = HostGen(plans=[{"segments": [
        {"id": "S1", "position": "opening", "role": "opening", "after_act": None, "reason": "r"},
        {"id": "S2", "position": "mid", "role": "transition", "after_act": "B03", "reason": "r"},
        {"id": "S4", "position": "final", "role": "outro", "after_act": None, "reason": "r"}]}])
    case, master = _story(db_session)
    case.resolution_status = "UNSOLVED"
    db_session.commit()

    first = J.create_job(db_session, case, master, ["en"], "pilot", 80.0, "preview")
    asyncio.run(J.run_job(first.id))
    db_session.expire_all()
    assert db_session.get(DocumentaryJob, first.id).status in {"completed", "completed_warnings"}

    job = J.create_job(db_session, case, master, ["en"], "plan", None, "preview")
    asyncio.run(J.run_job(job.id))
    db_session.expire_all()
    job = db_session.get(DocumentaryJob, job.id)
    stages = {s["name"]: s for s in json.loads(job.stages_json)}

    assert job.status in {"completed", "completed_warnings"}, (job.error, stages)
    assert stages["mvp_direct:en"]["status"] in ("done", "degraded") and stages["mvp_complete:en"]["status"] == "done"
    for name in ("performance:en", "voice:en", "mvp_host:en", "production:en", "render:en", "mvp_review:en"):
        assert stages[name]["status"] == "skipped", (name, stages[name])
    assert json.loads(job.result_json).get("tts_characters", {}).get("en", 0) == 0, "no narration is paid for"


@needs_ffmpeg
def test_a_planning_job_without_an_earlier_narration_says_so_instead_of_making_one(
        db_session, documentary_env, isolated_host_history, monkeypatch):
    from app.documentary import jobs as J

    case, master = _story(db_session)
    case.resolution_status = "UNSOLVED"
    db_session.commit()
    job = J.create_job(db_session, case, master, ["en"], "plan", None, "preview")
    asyncio.run(J.run_job(job.id))
    db_session.expire_all()
    job = db_session.get(DocumentaryJob, job.id)
    stages = {s["name"]: s for s in json.loads(job.stages_json)}
    assert job.status == "failed" and "uses the narration of an earlier run" in (job.error or "")
    assert stages["voice:en"]["status"] == "skipped" and json.loads(job.result_json or "{}").get("tts_characters", {}) == {}


@needs_ffmpeg
def test_a_narration_the_owner_approved_is_kept_by_the_next_run_which_does_not_make_or_prepare_it_again(
        db_session, documentary_env, isolated_host_history, monkeypatch):
    from test_host import HostGen

    from app.core.ai_config import ai_config
    from app.db.models import StoryVersion
    from app.documentary import jobs as J
    from app.documentary import voice_review as VRV

    monkeypatch.setattr(ai_config.voice, "review_languages", ["en"])
    monkeypatch.setattr(ai_config, "host", ai_config.host.model_copy(update={
        "min_gap_seconds": 0, "min_acts_between": 0, "max_total_share": 0.5}))
    documentary_env.host = HostGen(plans=[{"segments": [
        {"id": "S1", "position": "opening", "role": "opening", "after_act": None, "reason": "r"},
        {"id": "S2", "position": "mid", "role": "transition", "after_act": "B03", "reason": "r"},
        {"id": "S4", "position": "final", "role": "outro", "after_act": None, "reason": "r"}]}])
    case, master = _story(db_session)
    case.resolution_status = "UNSOLVED"
    db_session.commit()

    first = J.create_job(db_session, case, master, ["en"], "pilot", 80.0, "preview")
    asyncio.run(J.run_job(first.id))
    db_session.expire_all()
    first = db_session.get(DocumentaryJob, first.id)
    assert first.status == "failed" and "Awaiting voice review" in (first.error or ""), "the first run waits for the owner"
    stages = {s["name"]: s for s in json.loads(first.stages_json)}
    version = db_session.get(StoryVersion, stages["spoken:en"]["detail"]["version_id"])
    assert not VRV.kept(version, "en")
    VRV.approve(version, "approved by hand")
    sha = VRV.checksum(version)
    assert VRV.kept(version, "en")

    second = J.create_job(db_session, case, master, ["en"], "pilot", 80.0, "preview")
    asyncio.run(J.run_job(second.id))
    db_session.expire_all()
    second = db_session.get(DocumentaryJob, second.id)
    stages = {s["name"]: s for s in json.loads(second.stages_json)}
    assert stages["voice:en"]["status"] == "skipped" and "approved is kept" in json.dumps(stages["voice:en"]), stages["voice:en"]
    assert "Awaiting voice review" not in (second.error or ""), second.error
    assert VRV.checksum(version) == sha, "the approved narration is the very same file"
    manifest = json.loads(VRV.folder(version).joinpath("manifest.json").read_text(encoding="utf-8"))
    assert manifest.get("mix", {}).get("files", {}).get("documentary_wav"), "the music is mixed under the approved narration (the film's sound is that mix)"
    assert VRV.folder(version).joinpath("documentary.mp3").exists()
    assert json.loads(second.result_json or "{}").get("tts_characters", {}).get("en", 0) == 0, "nothing is voiced again"
    VRV.folder(version).joinpath("narration.mp3").write_bytes(b"another narration")
    assert not VRV.kept(version, "en"), "an audio that is not the approved one is not kept"
