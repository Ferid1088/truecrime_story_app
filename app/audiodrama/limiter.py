"""A look-ahead limiter against a true-peak ceiling: the gain falls ahead of every hot sample and returns smoothly, so a peak never passes the ceiling and the signal is not clipped. The peak is that of the
signal a listener's converter reconstructs (ITU-R BS.1770 style), not only of the samples."""

from __future__ import annotations

import numpy as np

TAPS = 32                   # the windowed-sinc interpolator that finds the peaks between the samples
LOOK_AHEAD_S = 0.005
NEAR_DB = 6.0               # only samples within this much of the ceiling can hide a peak above it between them


def db(value: float) -> float:
    return 10 ** (value / 20)


def smooth(x: np.ndarray, width: int) -> np.ndarray:
    """A moving average of `width` samples (a running sum, linear in the length)."""
    if width <= 1:
        return x
    padded = np.concatenate([np.full(width // 2, x[0]), x, np.full(width - width // 2 - 1, x[-1])])
    total = np.cumsum(np.concatenate([[0.0], padded]))
    return ((total[width:] - total[:-width]) / width).astype(x.dtype)


class TruePeakLimiter:
    def __init__(self, rate: int, ceiling_db: float):
        self.rate, self.ceiling = rate, db(ceiling_db)

    def true_peak(self, signal: np.ndarray) -> np.ndarray:
        """The peak of every sample frame of `signal` ((samples, channels)): the sample peak, and where a sample is near the ceiling the peak of the signal between the samples (4x oversampling)."""
        peak = np.abs(signal).max(axis=1)
        near = np.nonzero(peak > self.ceiling * db(-NEAR_DB))[0]
        if len(near) == 0:
            return peak
        half = TAPS // 2
        offsets = np.arange(-half + 1, half + 1)
        window = np.kaiser(TAPS, 6.0)
        kernels = np.stack([np.sinc(offsets - phase) * window for phase in (0.25, 0.5, 0.75)])            # (3, taps): the points between the samples
        padded = np.pad(signal, ((half, half), (0, 0)))
        out = peak.copy()
        for start in range(0, len(near), 50_000):
            idx = near[start:start + 50_000]
            frames = np.lib.stride_tricks.sliding_window_view(padded, TAPS, axis=0)[idx + 1]               # (n, channels, taps), the taps run from idx - half + 1
            between = np.abs(np.einsum("ncs,ps->npc", frames, kernels)).max(axis=(1, 2))
            out[idx] = np.maximum(out[idx], between)
        return out

    def limit(self, signal: np.ndarray) -> tuple[np.ndarray, float, float]:
        """(the limited signal, its true peak before (linear), the share of samples whose gain was turned down). A signal under the ceiling comes back as it is."""
        peak = self.true_peak(signal)
        top = float(peak.max()) if len(peak) else 0.0
        if top <= self.ceiling:
            return signal, top, 0.0
        width = max(2, int(LOOK_AHEAD_S * self.rate))
        need = np.minimum(1.0, self.ceiling / np.maximum(peak, 1e-9)).astype(np.float32)
        floor = need.copy()
        for hot in np.nonzero(need < 1.0)[0]:
            lo, hi = max(0, hot - width), min(len(peak), hot + width + 1)
            np.minimum(floor[lo:hi], need[hot], out=floor[lo:hi])
        gain = smooth(floor, width)
        return signal * gain[:, None], top, float((gain < 0.999).mean())
