"""Adds the chosen library voices of `data/voice_library/shortlist.json` to the account (POST /v1/voices/add/{public_owner_id}/{voice_id}: one voice slot each) and voices the language's two adapted sample turns
(the mother's, the officer's: the lines `[<language>] B03 ...` and `[<language>] B06 ...` of `data/audiodrama/film_adapt_<language>.log`) with each chosen voice, into `--out/<language>/`. The key is the app's own
(TRUECRIME_ELEVENLABS_API_KEY through the provider settings, never printed), for the library calls and the voicing. The chosen voice per kind is the first of the shortlist whose name has no
word of `AVOID` (a grieving relative or an officer is not 'energetic', 'bright' or 'dramatic')."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from pathlib import Path

import httpx

from app.providers.voice.base import VoiceRequest
from app.providers.voice.elevenlabs import ElevenLabsVoiceProvider

BASE = "https://api.elevenlabs.io"
AVOID = re.compile(r"energetic|upbeat|bright|dramatic|epic|fun|smiley|youthful|sweet|cute|rapid|persuasive", re.IGNORECASE)
KINDS = {"family": "B03", "officer": "B06"}
SETTINGS = {"family": {"stability": 0.7, "similarity_boost": 0.75, "style": 0.0, "use_speaker_boost": True, "speed": 0.88}, "officer": {"stability": 0.75, "similarity_boost": 0.75, "style": 0.0, "use_speaker_boost": True, "speed": 0.93}}


def sample_text(language: str, beat: str) -> str:
    for line in Path(f"data/audiodrama/film_adapt_{language}{"2" if language == "de" else ""}.log").read_text(encoding="utf-8").splitlines():
        m = re.match(rf"\[{language}\] {beat} [^:]+: (.*)", line)
        if m:
            return m.group(1).strip()
    raise SystemExit(f"no sample text of {beat} for {language}")


def chosen(rows: list[dict]) -> dict | None:
    return next((r for r in rows if not AVOID.search(r["name"])), rows[0] if rows else None)


async def main(args) -> None:
    shortlist = json.loads(Path("data/voice_library/shortlist.json").read_text(encoding="utf-8"))
    provider = ElevenLabsVoiceProvider()
    client = httpx.Client(headers={"xi-api-key": provider.api_key}, timeout=60)
    picked: dict = {}
    for language in args.languages.split(","):
        for kind, beat in KINDS.items():
            row = chosen(shortlist[language][kind])
            if row is None:
                continue
            short = row["name"].split(" - ")[0].strip()
            r = client.post(f"{BASE}/v1/voices/add/{row['public_owner_id']}/{row['voice_id']}", json={"new_name": f"{short} ({language} {kind})"})
            if r.status_code != 200:
                print(language, kind, short, "add failed", r.status_code, r.text[:160])
                continue
            voice_id = r.json()["voice_id"]
            res = await provider.synthesize(VoiceRequest(text=sample_text(language, beat), voice_id=voice_id, model_id="eleven_v4", settings=SETTINGS[kind], language=language, language_code=language))
            target = Path(args.out) / language / f"{kind}_{short}_own_turn.mp3"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(res.audio)
            picked.setdefault(language, {})[kind] = {**row, "account_voice_id": voice_id, "characters": len(sample_text(language, beat))}
            print(language, kind, short, "added and voiced", voice_id[:6] + "…", flush=True)
    Path(args.out, "chosen.json").write_text(json.dumps(picked, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--languages", default="de,ar,es,it,fr,pt,tr")
    p.add_argument("--out", default="data/voice_library/own_turns")
    asyncio.run(main(p.parse_args()))
