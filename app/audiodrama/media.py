"""Audio files in and out: decoding to numbers (float32, mono or stereo) and encoding to mp3, with the app's ffmpeg."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

from app.core.media_tools import ffmpeg_bin


class MediaError(RuntimeError):
    pass


def _ffmpeg() -> str:
    binary = ffmpeg_bin()
    if not binary:
        raise MediaError("ffmpeg was not found (FFMPEG_BIN or short_form.production.ffmpeg_candidates)")
    return binary


def decode(path: str | Path, sample_rate: int) -> np.ndarray:
    """The file as mono float32 samples at `sample_rate`."""
    run = subprocess.run([_ffmpeg(), "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "1", "-ar", str(sample_rate), "-"],
                         capture_output=True, check=False)
    if run.returncode != 0 or not run.stdout:
        raise MediaError(f"ffmpeg could not read {path}: {run.stderr.decode('utf-8', 'replace')[:200]}")
    return np.frombuffer(run.stdout, dtype=np.float32).copy()


def encode_mp3(stereo: np.ndarray, path: str | Path, sample_rate: int, kbps: int) -> None:
    """`stereo` is (samples, 2) float32 in -1..1."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    run = subprocess.run([_ffmpeg(), "-y", "-v", "error", "-f", "f32le", "-ac", "2", "-ar", str(sample_rate), "-i", "-",
                          "-c:a", "libmp3lame", "-b:a", f"{kbps}k", str(path)],
                         input=np.ascontiguousarray(stereo, dtype=np.float32).tobytes(), capture_output=True, check=False)
    if run.returncode != 0:
        raise MediaError(f"ffmpeg could not write {path}: {run.stderr.decode('utf-8', 'replace')[:200]}")
