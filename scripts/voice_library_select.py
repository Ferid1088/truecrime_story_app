"""Chooses the native voices of a language's pool from the ElevenLabs voice library, adds them to the account and writes the pool into `config/parameters/audiodrama.json`.

Per language the pool holds enough clearly different voices for one film's people (up to 14): for each kind of person (a grieving mother and father, officers and examiners, a formal prosecutor or judge, finders
and witnesses) the library's voices labelled for the language with a native accent, usable at the normal rate, are ranked by what the kind needs (age, descriptive, use case) and how much they are used; each one's
free preview is fetched and measured (median pitch, loudness), and the voices of one gender are taken so that their pitches differ (at least `--min-semitones` apart), so two roles never sound alike. The chosen
ones are added to the account (POST /v1/voices/add: they use no custom voice slot) and written to the pool with a label saying what they were chosen by and that no person has heard them. The narrator's voice and
the premade voices of the pool stay (the premade ones last, as a fallback). The key is the app's own (TRUECRIME_ELEVENLABS_API_KEY through the provider settings, never printed)."""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
from pathlib import Path

import httpx

from app.audiodrama import media
from app.core.ai_config import ai_config
from app.core.media_tools import ffmpeg_bin
from app.providers.voice.elevenlabs import ElevenLabsVoiceProvider
from scripts.check_case_specifics import HITS

BASE = "https://api.elevenlabs.io"
NATIVE_ACCENTS = {"en": ("american", "british")}          # English has no single standard accent: the two the film is made in
WARM = ["calm", "soft", "warm", "mature", "gentle", "neutral", "pleasant"]
FORMAL = ["professional", "authoritative", "serious", "neutral", "deep", "calm"]
PLAIN = ["casual", "natural", "calm", "neutral", "pleasant", "confident"]
AVOID = re.compile(r"energetic|upbeat|bright|dramatic|epic|fun|smiley|youthful|sweet|cute|rapid|persuasive|trailer|cartoon|child|kid|baby|toddler", re.IGNORECASE)
# (kind, gender, how many, ages, descriptives, use cases, tone)
SLOTS = [
    ("family", "female", 3, ["middle_aged", "old"], WARM, ["conversational", "narrative_story", "characters_animation"], "subdued"),
    ("family", "male", 2, ["old", "middle_aged"], WARM, ["conversational", "narrative_story"], "subdued"),
    ("officer", "male", 3, ["middle_aged", "old"], FORMAL, ["conversational", "informative_educational", "narrative_story"], "neutral"),
    ("officer", "female", 1, ["middle_aged"], FORMAL, ["conversational", "informative_educational", "narrative_story"], "neutral"),
    ("formal", "male", 1, ["old", "middle_aged"], ["authoritative", "serious", "professional", "deep"], ["informative_educational", "narrative_story"], "neutral"),
    ("formal", "female", 1, ["middle_aged", "old"], ["authoritative", "serious", "professional"], ["informative_educational", "narrative_story"], "neutral"),
    ("witness", "male", 3, ["middle_aged", "young", "old"], PLAIN, ["conversational", "social_media", "narrative_story"], "subdued"),
    ("witness", "female", 2, ["middle_aged", "young"], PLAIN, ["conversational", "social_media", "narrative_story"], "subdued"),
]


def pool_of(client: httpx.Client, language: str, gender: str) -> list[dict]:
    rows, seen = [], set()
    for page in range(4):
        r = client.get(f"{BASE}/v1/shared-voices", params={"language": language, "gender": gender, "page_size": 100, "page": page, "sort": "usage_character_count_1y"})
        r.raise_for_status()
        for v in r.json().get("voices", []):
            native = v.get("accent") in ("", "standard", None) or (v.get("locale") or "").lower().startswith(language) or v.get("accent") in NATIVE_ACCENTS.get(language, ())
            if v["voice_id"] in seen or not (v.get("free_users_allowed") and (v.get("rate") or 1.0) <= 1.0 and v.get("language") == language and native and v.get("preview_url")) or AVOID.search(v["name"]):
                continue
            seen.add(v["voice_id"])
            rows.append(v)
    return rows


def measure(client: httpx.Client, voice: dict, folder: Path) -> dict:
    path = folder / f"{voice['voice_id']}.mp3"
    if not path.exists():
        path.write_bytes(client.get(voice["preview_url"]).content)
    cal = ai_config.audiodrama_settings().calibration
    f0 = media.median_f0(str(path), 22050, cal.f0_min_hz, cal.f0_max_hz)
    run = subprocess.run([ffmpeg_bin(), "-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True)
    lufs = re.findall(r"I:\s+(-?[\d.]+) LUFS", run.stderr)
    return {"f0_hz": round(f0, 1) if f0 else None, "lufs": float(lufs[-1]) if lufs else None}


def choose(client: httpx.Client, language: str, folder: Path, min_semitones: float) -> list[dict]:
    pools = {g: pool_of(client, language, g) for g in ("female", "male")}
    taken: set[str] = set()
    chosen: list[dict] = []
    for relaxed in (False, True):           # first the fit the kind of person asks for, then (for a kind that did not get its voices) any native voice of the gender, the most used first
        for kind, gender, count, ages, descriptives, uses, tone in SLOTS:
            have = sum(1 for c in chosen if c["kind"] == kind and c["gender"] == gender)
            fits = [v for v in pools[gender] if v["voice_id"] not in taken and (relaxed or (v.get("age") in ages and v.get("descriptive") in descriptives and v.get("use_case") in uses))]
            fits.sort(key=lambda v: (v.get("age") not in ages, -(v.get("usage_character_count_1y") or 0)))
            for v in fits[:25]:
                if have >= count:
                    break
                m = measure(client, v, folder)
                same = [c["f0_hz"] for c in chosen if c["gender"] == gender and c["f0_hz"]]
                if m["f0_hz"] and any(abs(12 * math.log2(m["f0_hz"] / f)) < min_semitones for f in same):
                    continue                # sounds like a voice already chosen for another role
                chosen.append({"kind": kind, "tone": tone, "name": v["name"], "voice_id": v["voice_id"], "public_owner_id": v["public_owner_id"], "gender": gender, "age": v["age"], "descriptive": v["descriptive"],
                               "use_case": v["use_case"], "accent": v.get("accent"), "locale": v.get("locale"), "usage_1y": v.get("usage_character_count_1y"), **m})
                taken.add(v["voice_id"])
                have += 1
    return chosen


def add(client: httpx.Client, language: str, voice: dict) -> str | None:
    short = voice["name"].split(" - ")[0].split(" – ")[0].strip()
    r = client.post(f"{BASE}/v1/voices/add/{voice['public_owner_id']}/{voice['voice_id']}", json={"new_name": f"{short} ({language} {voice['kind']})"})
    if r.status_code == 200:
        return r.json()["voice_id"]
    if r.status_code == 400 and "already" in r.text.lower():
        return voice["voice_id"]
    print("add failed", language, short, r.status_code, r.text[:120], flush=True)
    return None


def write_pool(result: dict, how: str = "library metadata and the measured preview", append: bool = False) -> None:
    """Writes the chosen voices of the languages in `result` into the pool of the audio drama's config: the native ones first, the premade ones (the fallback) after them."""
    config = Path("config/parameters/audiodrama.json")
    data = json.loads(config.read_text(encoding="utf-8"))
    pools = data["audiodrama"]["voices_by_language"]
    for language, voices in result.items():
        fallback = [v for v in pools.get(language, []) if v["label_source"].startswith("ElevenLabs premade")]
        if append:
            fallback = pools.get(language, [])
        native, names = [], {v["name"] for v in fallback}
        for v in voices:
            name = v["name"].split(" - ")[0].split(" – ")[0].strip()
            name = f"{name[0]}. ({language})" if HITS.search(name) else name          # the label of a voice never holds a name of a case (the genericity check)
            unique, n = name, 1
            while unique in names:
                n += 1
                unique = f"{name} ({language} {n})"
            name = unique
            names.add(name)
            native.append({"name": name, "id": v["account_voice_id"], "gender": v["gender"], "age": v["age"], "character": f"{v['descriptive']}, {v['use_case']}; chosen for {v['kind']}", "tone": v["tone"],
                           "label_source": f"ElevenLabs voice library voice labelled for {language} (accent {v.get('accent') or 'standard'}, locale {v.get('locale')}, used {v.get('usage_1y') or v.get('usage_character_count_1y')} characters in a year), added to the account; chosen by {how} (pitch {v['f0_hz']} Hz, {v['lufs']} LUFS), clearly different in pitch from the other voices of its gender; NOT heard by a person or the listener model: unverified"})
        pools[language] = (fallback + native) if append else (native + fallback)
    config.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--languages", default="de,ar,es,it,fr,pt,tr")
    p.add_argument("--min-semitones", type=float, default=1.0)
    p.add_argument("--out", default="data/voice_library/selected.json")
    p.add_argument("--no-add", action="store_true")
    p.add_argument("--append", action="store_true", help="keep the language's pool as it is and add the chosen voices after it (the English cast stays first)")
    args = p.parse_args()
    key = ElevenLabsVoiceProvider().api_key
    client = httpx.Client(headers={"xi-api-key": key}, timeout=90)
    folder = Path("data/voice_library/previews")
    folder.mkdir(parents=True, exist_ok=True)
    result = {}
    for language in args.languages.split(","):
        voices = choose(client, language, folder, args.min_semitones)
        for v in voices:
            v["account_voice_id"] = v["voice_id"] if args.no_add else add(client, language, v)
        result[language] = [v for v in voices if v["account_voice_id"]]
        print(language, [(v["kind"], v["name"].split(" - ")[0], v["gender"], v["f0_hz"]) for v in result[language]], flush=True)
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.no_add:
        return          # nothing is written to the pool for voices that are not in the account
    write_pool(result, append=args.append)

if __name__ == "__main__":
    main()
