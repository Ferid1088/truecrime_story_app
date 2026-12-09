"""Compares the best library voices of a language per kind of person on the language's own sample turns and writes the chosen ones into the pool. Per kind (the slots of `voice_library_select.SLOTS`) the
two best candidates are taken (native accent of `ACCENTS`, verified for the film's voice model, the normal rate, ranked by use) and added to the account; each voices the language's adapted sample turn (the mother's
for a relative or a witness, the officer's for an officer or a formal voice: `data/audiodrama/film_adapt_<language>.log`), and the Desktop folder `Voices <name>` gets the files (role and voice name). The one chosen
per kind is the candidate whose measured pitch is closest to what the kind needs (`TARGET_HZ`), then the more used; a voice is never chosen twice and voices of one gender differ in pitch. The owner's own voices of
the language (his cloned voice, library voices he added before) are candidates too when `--own` is given; a cloned or generated voice of another language never is. The pool is written like `voice_library_select`
does, with the label saying what chose it (measurement, not heard by a person)."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import re
from pathlib import Path

import httpx

from app.core.ai_config import ai_config
from app.providers.voice.base import VoiceRequest
from app.providers.voice.elevenlabs import ElevenLabsVoiceProvider
from scripts import voice_library_select as S

ACCENTS = {"tr": {"istanbul", "standard", ""}, "ar": {"modern standard"}}          # a dialect voice reads a standard text with the wrong colour
TARGET_HZ = {("family", "female"): 200, ("family", "male"): 115, ("officer", "male"): 110, ("officer", "female"): 210, ("formal", "male"): 100, ("formal", "female"): 200, ("witness", "male"): 125, ("witness", "female"): 210}
SETTINGS = {"subdued": {"stability": 0.7, "similarity_boost": 0.75, "style": 0.0, "use_speaker_boost": True, "speed": 0.88}, "neutral": {"stability": 0.75, "similarity_boost": 0.75, "style": 0.0, "use_speaker_boost": True, "speed": 0.93}}


def sample(language: str, kind: str) -> str:
    beat = "B06" if kind in ("officer", "formal") else "B03"
    name = f"data/audiodrama/film_adapt_{language}{'2' if language == 'de' else ''}.log"
    for line in Path(name).read_text(encoding="utf-8").splitlines():
        m = re.match(rf"\[{language}\] {beat} [^:]+: (.*)", line)
        if m:
            return m.group(1).strip()
    raise SystemExit(f"no sample for {language} {beat}")


def candidates(client: httpx.Client, language: str, folder: Path, per_kind: int) -> tuple[dict, dict]:
    model = ai_config.audiodrama_settings().model_id
    pools = {g: [v for v in S.pool_of(client, language, g) if (v.get("accent") or "") in ACCENTS.get(language, {v.get("accent") or ""})
                 and any(x.get("language") == language and x.get("model_id") == model for x in (v.get("verified_languages") or []))] for g in ("female", "male")}
    taken: set[str] = set()
    out: dict = {}
    counts: dict = {}
    for kind, gender, count, ages, descriptives, uses, tone in S.SLOTS:
        fits = [v for v in pools[gender] if v["voice_id"] not in taken and v.get("age") in ages and v.get("descriptive") in descriptives]
        fits.sort(key=lambda v: (v.get("use_case") not in uses, -(v.get("usage_character_count_1y") or 0)))
        rows = []
        for v in fits[:12]:
            rows.append({**v, **S.measure(client, v, folder), "kind": kind, "tone": tone})
            taken.add(v["voice_id"])
            if len(rows) == count + per_kind * 2:
                break
        rows.sort(key=lambda r: (abs(12 * math.log2(r["f0_hz"] / TARGET_HZ[(kind, gender)])) if r["f0_hz"] else 99, -(r.get("usage_character_count_1y") or 0)))
        out[(kind, gender)] = rows[:count + per_kind]
        counts[(kind, gender)] = count
    return out, counts


async def main(args) -> None:
    provider = ElevenLabsVoiceProvider()
    client = httpx.Client(headers={"xi-api-key": provider.api_key}, timeout=90)
    language, desktop = args.language, Path.home() / "Desktop" / f"Voices {args.folder}"
    desktop.mkdir(exist_ok=True)
    folder = Path("data/voice_library/previews")
    found, counts = candidates(client, language, folder, args.per_kind)
    chosen, characters = [], 0
    for (kind, gender), rows in found.items():
        for rank, row in enumerate(rows):
            voice_id = S.add(client, language, {**row, "kind": kind})
            if not voice_id:
                continue
            if rank >= args.per_kind and rank >= counts[(kind, gender)]:
                continue
            text = sample(language, kind)
            res = await provider.synthesize(VoiceRequest(text=text, voice_id=voice_id, model_id=ai_config.audiodrama_settings().model_id, settings=SETTINGS[row["tone"]], language=language, language_code=language))
            characters += len(text)
            short = row["name"].split(" - ")[0].strip()
            (desktop / f"{kind}-{gender} - {rank + 1} {'GEWAEHLT' if rank < counts[(kind, gender)] else 'Alternative'} - {short}.mp3").write_bytes(res.audio)
            if rank < counts[(kind, gender)]:
                chosen.append({**row, "account_voice_id": voice_id, "gender": gender})
    print(language, "characters synthesized", characters, [(c["kind"], c["gender"][0], c["name"].split(" - ")[0], c["f0_hz"]) for c in chosen], flush=True)
    Path(f"data/voice_library/compare_{language}.json").write_text(json.dumps(chosen, ensure_ascii=False, indent=1), encoding="utf-8")
    S.write_pool({language: chosen}, "library metadata, the measured preview and the language's own sample turn voiced (the pitch nearest to what the kind of person needs)")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--language", required=True)
    p.add_argument("--folder", required=True)
    p.add_argument("--per-kind", type=int, default=2)
    asyncio.run(main(p.parse_args()))
