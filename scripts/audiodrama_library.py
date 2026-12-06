"""Make the location library and the motifs a plan's cards use (paid sound calls only for files that do not exist yet) and print the loudness of every file before and after the normalisation.

    PYTHONPATH=. .venv/bin/python scripts/audiodrama_library.py --work data/audiodrama/test2 --minutes 5
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from app.audiodrama import media
from app.audiodrama.cards import first_cards
from app.audiodrama.director import load_plan
from app.audiodrama.library import LocationLibrary
from app.audiodrama.music import MotifLibrary
from app.audiodrama.studio import SoundStudio
from app.core.ai_config import ai_config


async def main(args) -> None:
    cfg = ai_config.audiodrama_settings()
    _, cards, _, _ = load_plan(Path(args.work), cfg)
    cards = first_cards(cards, args.minutes, cfg.drama.words_per_second)
    studio = SoundStudio(Path(cfg.work_dir))
    wanted: dict[str, set[str]] = {}
    for card in cards:
        if card.location:
            wanted.setdefault(card.location, set()).update(card.spots)
    library, motifs = LocationLibrary(studio, cfg), MotifLibrary(studio, cfg)
    wanted_motifs = {c.motif for c in cards if c.motif} | {cfg.entry.theme_open, cfg.entry.theme_close, cfg.entry.grief_motif, cfg.entry.past_motif_default, "sting"}
    specs = {**library.specs(wanted), **{f"motif:{m}": motifs.spec(m) for m in sorted(wanted_motifs)}}
    print(f"{'file':44s} {'layer':6s} {'model LUFS':>10s} {'normalised LUFS':>16s}")
    for cue, spec in specs.items():
        path = await studio.sound(spec)
        raw, _ = studio.files_of(spec)
        print(f"{cue:44s} {spec.layer:6s} {media.measure_loudness(str(raw))[0]!s:>10.10s} {media.measure_loudness(str(path))[0]!s:>16.16s}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--work", required=True)
    p.add_argument("--minutes", type=float)
    sys.exit(asyncio.run(main(p.parse_args())) or 0)
