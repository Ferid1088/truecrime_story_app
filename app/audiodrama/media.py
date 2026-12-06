"""Audio files in and out: decoding to numbers (float32, mono or stereo) and encoding to mp3, with the app's ffmpeg."""

from __future__ import annotations

import re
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


_VALUE = re.compile(r"^\s*(I|Peak):\s+(-?[\d.]+|-inf)\s+(?:LUFS|dBFS)\s*$", re.M)


def measure_loudness(path: str | Path) -> tuple[float | None, float | None]:
    """(integrated loudness in LUFS, true peak in dBTP) of a file by EBU R128 (ffmpeg ebur128, silence gated out); None where the file is too short or silent to measure."""
    run = subprocess.run([_ffmpeg(), "-nostats", "-v", "info", "-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, check=False)
    text = run.stderr.decode("utf-8", "replace")
    summary = text[text.rfind("Summary:"):] if "Summary:" in text else ""
    found = {k: v for k, v in _VALUE.findall(summary)}
    number = lambda key: None if key not in found or found[key] == "-inf" else float(found[key])      # noqa: E731
    return number("I"), number("Peak")


def time_stretch(samples: np.ndarray, sample_rate: int, factor: float) -> np.ndarray:
    """The samples played `factor` times as fast at the same pitch (ffmpeg atempo): 1.2 is a fifth faster, 0.8 a quarter slower."""
    if abs(factor - 1.0) < 1e-3 or len(samples) == 0:
        return samples
    run = subprocess.run([_ffmpeg(), "-v", "error", "-f", "f32le", "-ac", "1", "-ar", str(sample_rate), "-i", "-", "-af", f"atempo={factor:.4f}", "-f", "f32le", "-ac", "1", "-ar", str(sample_rate), "-"],
                         input=np.ascontiguousarray(samples, dtype=np.float32).tobytes(), capture_output=True, check=False)
    if run.returncode != 0 or not run.stdout:
        raise MediaError(f"ffmpeg could not stretch the audio: {run.stderr.decode('utf-8', 'replace')[:200]}")
    return np.frombuffer(run.stdout, dtype=np.float32).copy()
