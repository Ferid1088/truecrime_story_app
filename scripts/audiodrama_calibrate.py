"""The per-voice calibration of the audio tags (E2 of the panel): each voice of a case's cast says one neutral sentence plain and with each state tag; the median pitch, the loudness, the pace and a
recogniser's transcript are compared, and a tag word in the transcript is reported as a leak. Written to data/audiodrama/calibration.json (numbers only).

    PYTHONPATH=. .venv/bin/python scripts/audiodrama_calibrate.py --work data/audiodrama/test2 --language fa
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path

import numpy as np

from app.audiodrama import media
from app.audiodrama.cards import first_cards
from app.audiodrama.casting import CastingAllocator
from app.audiodrama.director import load_plan
from app.audiodrama.models import Character, Line
from app.audiodrama.studio import TakeStudio
from app.core.ai_config import ai_config


def median_f0(path: str, rate: int, low: float, high: float) -> float | None:
    """The median pitch (Hz) of the voiced frames of a file by autocorrelation (numpy only; a rough number that is only compared between the same voice's takes)."""
    data = media.decode(path, rate)
    frame, hop = int(0.04 * rate), int(0.02 * rate)
    lags = range(int(rate / high), int(rate / low))
    found = []
    for start in range(0, len(data) - frame, hop):
        piece = data[start:start + frame] - data[start:start + frame].mean()
        if np.sqrt(np.mean(piece ** 2)) < 0.02:
            continue
        corr = np.correlate(piece, piece, "full")[frame - 1:]
        peak = max(lags, key=lambda lag: corr[lag])
        if corr[peak] > 0.4 * corr[0]:
            found.append(rate / peak)
    return float(np.median(found)) if found else None


async def main(args) -> None:
    cfg = ai_config.audiodrama_settings()
    work = Path(args.work)
    cast, cards, _, _ = load_plan(work, cfg)
    cards = cards[:args.cards] if args.cards else first_cards(cards, args.minutes, cfg.drama.words_per_second)
    casting = CastingAllocator(cfg).allocate(cast, cards, cfg.pool(args.language))
    cal = cfg.calibration
    sentence = cal.sentences[args.language]
    studio = TakeStudio(Path(cfg.work_dir))
    from app.documentary.asr import FasterWhisperASR
    from app.documentary.audio import pcm16k_float32
    model = FasterWhisperASR()._model(args.language)
    out: dict[str, dict] = {}
    used = {r for c in cards for r in (*c.speaking, *(w.role for w in c.entry_walla))}
    for role, voice in ((r, v) for r, v in casting.voices.items() if r in used):
        character = Character(key=role, voice_id=voice.id, voice_name=voice.name, gender=voice.gender)
        rows = {}
        for tag in ["", *cal.tags]:
            line = Line(id=f"cal-{voice.name}-{tag or 'plain'}", speaker=role, text=sentence, tag=cfg.audio_tags.tags[tag] if tag else "", tag_mode="set" if tag else "")
            take = await studio.take(character, line, args.language)
            lufs, _peak = media.measure_loudness(take.path)
            heard = " ".join(s.text.strip() for s in model.transcribe(pcm16k_float32(take.path), language=args.language, condition_on_previous_text=False)[0])
            leaked = [w for w in cal.leak_words if re.search(rf"\b{w}\b", heard, re.IGNORECASE)]
            rows[tag or "plain"] = {"f0_hz": median_f0(take.path, cfg.mix.sample_rate, cal.f0_min_hz, cal.f0_max_hz), "lufs": lufs, "seconds": round(take.speech_end - take.speech_start, 2), "heard": heard, "leaked": leaked}
        plain = rows["plain"]["f0_hz"]
        for row in rows.values():
            row["f0_semitones_vs_plain"] = round(12 * np.log2(row["f0_hz"] / plain), 2) if row["f0_hz"] and plain else None
        out[f"{voice.name} ({role})"] = rows
    target = Path(cfg.work_dir) / "calibration.json"
    target.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    leaks = {k: [t for t, r in v.items() if r["leaked"]] for k, v in out.items()}
    print(f"{studio.paid_characters} characters voiced; leaks: {leaks}")
    for voice, rows in out.items():
        print(voice, {t: r["f0_semitones_vs_plain"] for t, r in rows.items()})


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--work", required=True)
    p.add_argument("--language", default="fa")
    p.add_argument("--minutes", type=float)
    p.add_argument("--cards", type=int)
    sys.exit(asyncio.run(main(p.parse_args())) or 0)
