"""The loudness of voices: integrated loudness (LUFS) and true peak of every mp3 in a folder, one row per voice (the dry takes `NNN_Lxxx_Voice.mp3` of a review, or voice samples `Voice_...mp3`).
    PYTHONPATH=. .venv/bin/python scripts/audiodrama_loudness.py FOLDER"""

from __future__ import annotations

import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from app.audiodrama.media import measure_loudness
from app.core.ai_config import ai_config


def voice_of(name: str) -> str:
    take = re.match(r"^\d{3}_L\d+_(.+)\.mp3$", name)
    return take.group(1) if take else name.split("_")[0]


def main(folder: Path) -> int:
    loud = ai_config.audiodrama_settings().loudness
    rows: dict[str, list[tuple[float, float | None]]] = defaultdict(list)
    for path in sorted(folder.glob("*.mp3")):
        lufs, peak = measure_loudness(path)
        if lufs is not None:
            rows[voice_of(path.name)].append((lufs, peak))
    print(f"target {loud.target_lufs:g} LUFS, allowed deviation {loud.max_deviation_lu:g} LU, true-peak ceiling {loud.true_peak_db:g} dBTP")
    print(f"{'voice':12} {'takes':>5} {'mean LUFS':>10} {'min':>7} {'max':>7} {'off target':>11} {'true peak (max)':>16}")
    for voice, values in sorted(rows.items(), key=lambda kv: statistics.mean(v[0] for v in kv[1])):
        lufs = [v[0] for v in values]
        peaks = [v[1] for v in values if v[1] is not None]
        mean = statistics.mean(lufs)
        print(f"{voice:12} {len(values):>5} {mean:>10.1f} {min(lufs):>7.1f} {max(lufs):>7.1f} {mean - loud.target_lufs:>+10.1f}  {max(peaks) if peaks else float('nan'):>15.1f}")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
