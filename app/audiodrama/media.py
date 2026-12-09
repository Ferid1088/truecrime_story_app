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


def voiced_end(path: str | Path, floor_db: float, rate: int = 16000, frame_s: float = 0.01) -> float | None:
    """The time (seconds) up to which a take is heard: the end of the last frame whose RMS is within `floor_db` of the loudest frame (None for silence)."""
    data = decode(path, rate)
    frame = int(frame_s * rate)
    count = len(data) // frame
    if not count:
        return None
    rms = np.sqrt(np.mean(data[:count * frame].reshape(count, frame) ** 2, axis=1))
    if rms.max() <= 0:
        return None
    heard = np.nonzero(rms >= rms.max() * 10 ** (floor_db / 20))[0]
    return float((heard[-1] + 1) * frame_s) if len(heard) else None


def encode_mp3(stereo: np.ndarray, path: str | Path, sample_rate: int, kbps: int) -> None:
    """`stereo` is (samples, 2) float32 in -1..1."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    run = subprocess.run([_ffmpeg(), "-y", "-v", "error", "-f", "f32le", "-ac", "2", "-ar", str(sample_rate), "-i", "-",
                          "-c:a", "libmp3lame", "-b:a", f"{kbps}k", str(path)],
                         input=np.ascontiguousarray(stereo, dtype=np.float32).tobytes(), capture_output=True, check=False)
    if run.returncode != 0:
        raise MediaError(f"ffmpeg could not write {path}: {run.stderr.decode('utf-8', 'replace')[:200]}")


def encode_wav(samples: np.ndarray, path: str | Path, sample_rate: int) -> None:
    """`samples` is mono float32; written as 32-bit float wav (no quantisation of a very quiet bed)."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    run = subprocess.run([_ffmpeg(), "-y", "-v", "error", "-f", "f32le", "-ac", "1", "-ar", str(sample_rate), "-i", "-", "-c:a", "pcm_f32le", str(path)],
                         input=np.ascontiguousarray(samples, dtype=np.float32).tobytes(), capture_output=True, check=False)
    if run.returncode != 0:
        raise MediaError(f"ffmpeg could not write {path}: {run.stderr.decode('utf-8', 'replace')[:200]}")


ABSOLUTE_GATE_LUFS = -70.0          # EBU R128: what is quieter than this is not measured
_VALUE = re.compile(r"^\s*(I|Peak):\s+(-?[\d.]+|-inf)\s+(?:LUFS|dBFS)\s*$", re.M)


def _parse_loudness(stderr: bytes) -> tuple[float | None, float | None]:
    text = stderr.decode("utf-8", "replace")
    summary = text[text.rfind("Summary:"):] if "Summary:" in text else ""
    found = {k: v for k, v in _VALUE.findall(summary)}
    number = lambda key: None if key not in found or found[key] == "-inf" else float(found[key])      # noqa: E731
    return number("I"), number("Peak")


def measure_loudness(path: str | Path) -> tuple[float | None, float | None]:
    """(integrated loudness in LUFS, true peak in dBTP) of a file by EBU R128 (ffmpeg ebur128, silence gated out); None where the file is too short or silent to measure."""
    run = subprocess.run([_ffmpeg(), "-nostats", "-v", "info", "-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, check=False)
    return _parse_loudness(run.stderr)


def measure_samples(samples: np.ndarray, sample_rate: int) -> tuple[float | None, float | None]:
    """The same measurement of samples in memory: mono (n,) or stereo (n, 2) float32."""
    channels = 1 if samples.ndim == 1 else samples.shape[1]
    run = subprocess.run([_ffmpeg(), "-nostats", "-v", "info", "-f", "f32le", "-ac", str(channels), "-ar", str(sample_rate), "-i", "-", "-af", "ebur128=peak=true", "-f", "null", "-"],
                         input=np.ascontiguousarray(samples, dtype=np.float32).tobytes(), capture_output=True, check=False)
    return _parse_loudness(run.stderr)


def time_stretch(samples: np.ndarray, sample_rate: int, factor: float) -> np.ndarray:
    """The samples played `factor` times as fast at the same pitch (ffmpeg atempo): 1.2 is a fifth faster, 0.8 a quarter slower."""
    if abs(factor - 1.0) < 1e-3 or len(samples) == 0:
        return samples
    run = subprocess.run([_ffmpeg(), "-v", "error", "-f", "f32le", "-ac", "1", "-ar", str(sample_rate), "-i", "-", "-af", f"atempo={factor:.4f}", "-f", "f32le", "-ac", "1", "-ar", str(sample_rate), "-"],
                         input=np.ascontiguousarray(samples, dtype=np.float32).tobytes(), capture_output=True, check=False)
    if run.returncode != 0 or not run.stdout:
        raise MediaError(f"ffmpeg could not stretch the audio: {run.stderr.decode('utf-8', 'replace')[:200]}")
    return np.frombuffer(run.stdout, dtype=np.float32).copy()


def normalise(source: str | Path, target: str | Path, lufs: float, peak_ceiling_db: float, sample_rate: int) -> tuple[float, float]:
    """The file at `source` brought to `lufs` (integrated, EBU R128) and written to `target` as a mono wav; the gain never lets the file's true peak pass `peak_ceiling_db`.
    The loudness is measured on the mono samples that are written (a stereo file with two equal channels would measure 3 LU louder than the mono the mixer uses).
    Returns (loudness before, gain applied). A file with no measurable loudness is an error: gain cannot be computed for silence."""
    samples = decode(source, sample_rate)
    before, true_peak = measure_samples(samples, sample_rate)
    if before is None or before <= ABSOLUTE_GATE_LUFS:
        raise MediaError(f"{source} has no measurable loudness (silent or too short): it cannot be normalised")
    gain = lufs - before
    if true_peak is not None:
        gain = min(gain, peak_ceiling_db - true_peak)
    encode_wav(samples * np.float32(10 ** (gain / 20)), target, sample_rate)
    return before, gain


def median_f0(path: str, rate: int, low: float, high: float) -> float | None:
    """The median pitch (Hz) of the voiced frames of a file by autocorrelation (numpy only; a rough number that is only compared between the same voice's takes)."""
    data = decode(path, rate)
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
