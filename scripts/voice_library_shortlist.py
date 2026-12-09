"""The best native ElevenLabs voices of a language per kind of person, from the voice library (GET /v1/shared-voices): voices labelled for the language with a native accent, usable on the account's plan at the
normal rate, ordered by how much they are used, filtered by what the kind of person needs (a grieving relative: a calm, soft, middle-aged or older woman; an officer or examiner: a calm, professional, middle-aged
man; a finder or witness: a natural, conversational man). Only the library's own free preview samples are fetched here; nothing is added to the account and nothing is voiced (see --add for the chosen ones).
The key is the app's own (TRUECRIME_ELEVENLABS_API_KEY through the provider settings, never printed)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import httpx

from app.providers.voice.elevenlabs import ElevenLabsVoiceProvider

BASE = "https://api.elevenlabs.io"
KINDS = {
    "family": {"gender": "female", "age": ["middle_aged", "old"], "descriptive": ["calm", "soft", "warm", "mature", "gentle", "neutral", "pleasant"], "use_case": ["conversational", "narrative_story", "characters_animation"]},
    "officer": {"gender": "male", "age": ["middle_aged", "old"], "descriptive": ["calm", "professional", "authoritative", "serious", "neutral", "deep"], "use_case": ["conversational", "informative_educational", "narrative_story"]},
    "witness": {"gender": "male", "age": ["middle_aged", "young", "old"], "descriptive": ["casual", "natural", "calm", "neutral", "pleasant", "confident"], "use_case": ["conversational", "social_media", "narrative_story"]},
}
LOCALES = {"de": "de", "ar": "ar", "es": "es", "it": "it", "fr": "fr", "pt": "pt", "tr": "tr"}


def candidates(client: httpx.Client, language: str, kind: str, count: int) -> list[dict]:
    rules, found = KINDS[kind], []
    for page in range(3):
        r = client.get(f"{BASE}/v1/shared-voices", params={"language": LOCALES[language], "gender": rules["gender"], "page_size": 100, "page": page, "sort": "usage_character_count_1y"})
        r.raise_for_status()
        for v in r.json().get("voices", []):
            native = v.get("accent") in ("", "standard", None) or (v.get("locale") or "").lower().startswith(language)
            if (v.get("free_users_allowed") and (v.get("rate") or 1.0) <= 1.0 and v.get("language") == language and native and v.get("age") in rules["age"]
                    and v.get("descriptive") in rules["descriptive"] and v.get("use_case") in rules["use_case"] and v.get("preview_url")):
                found.append(v)
        if len(found) >= count:
            break
    return found[:count]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--languages", default="de,ar,es,it,fr,pt,tr")
    p.add_argument("--per-kind", type=int, default=3)
    p.add_argument("--out", default="data/voice_library")
    args = p.parse_args()
    client = httpx.Client(headers={"xi-api-key": ElevenLabsVoiceProvider().api_key}, timeout=60)
    out = Path(args.out)
    result: dict = {}
    for language in args.languages.split(","):
        for kind in KINDS:
            rows = candidates(client, language, kind, args.per_kind)
            result.setdefault(language, {})[kind] = [{k: v.get(k) for k in ("name", "voice_id", "public_owner_id", "accent", "age", "gender", "descriptive", "use_case", "category", "usage_character_count_1y", "locale", "preview_url")} for v in rows]
            for row in result[language][kind]:
                target = out / language / f"{kind}_{row['name'].split(' - ')[0].strip()}.mp3"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(client.get(row["preview_url"]).content)
            print(language, kind, [f"{r['name']} ({r['age']}, {r['descriptive']}, {r['use_case']})" for r in result[language][kind]], flush=True)
    (out / "shortlist.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
