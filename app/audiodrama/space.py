"""A voice in a space, heard from one listening point. What a listener uses to place a voice (research: designingsound.org on auditory perspective, Sound On Sound on depth): the level, the
loss of the highs with distance and through walls, the ratio of direct voice to room reverb (the reverb stays where it is while the voice gets quieter), the time before the first reflections, the boost of
the lows of a very close voice (proximity) and, for a phone or a radio, the narrow band. Everything is a table of the config (audiodrama.space); the room's reverb is built from its numbers."""

from __future__ import annotations

import numpy as np

from app.audiodrama.settings import Perspective, Space, SpaceSettings

PROXIMITY_CORNER_HZ = 200.0


def db(value: float) -> float:
    return 10 ** (value / 20)


def shape(x: np.ndarray, rate: int, highpass_hz: float, lowpass_hz: float, proximity_db: float = 0.0) -> np.ndarray:
    """The signal through a second-order high-pass and a fourth-order low-pass (zero-phase, in the frequency domain) and a low shelf of `proximity_db` below 200 Hz."""
    if len(x) == 0:
        return x
    size = 1 << (len(x) - 1).bit_length()
    freq = np.fft.rfftfreq(size, 1 / rate)
    gain = np.ones(len(freq))
    gain *= 1 / np.sqrt(1 + (highpass_hz / np.maximum(freq, 1e-3)) ** 4)
    gain *= 1 / np.sqrt(1 + (freq / lowpass_hz) ** 8)
    if proximity_db:
        gain *= 1 + (db(proximity_db) - 1) / (1 + (freq / PROXIMITY_CORNER_HZ) ** 2)
    return np.fft.irfft(np.fft.rfft(x, size) * gain, size)[:len(x)].astype(np.float32)


def pink_block(rate: int, seconds: float, level_db: float, seed: int, lowpass_hz: float = 0.0) -> np.ndarray:
    """Pink noise of `seconds` at `level_db` (dBFS RMS), made from a seeded generator: the room tone every voice and every mix shares. With `lowpass_hz` its top is rolled off (two poles) so that it is a room,
    never a hiss."""
    size = int(seconds * rate)
    spectrum = np.fft.rfft(np.random.default_rng(seed).standard_normal(size))
    weight = np.arange(len(spectrum), dtype=np.float64)
    weight[0] = 1.0
    spectrum = spectrum / np.sqrt(weight)
    if lowpass_hz:
        spectrum = spectrum / (1.0 + (np.fft.rfftfreq(size, 1 / rate) / lowpass_hz) ** 4)
    pink = np.fft.irfft(spectrum, size)
    return (pink / np.sqrt(np.mean(pink ** 2)) * db(level_db)).astype(np.float32)


def spectral_centroid(x: np.ndarray, rate: int) -> float:
    """The centre of mass of the spectrum in Hz (a duller voice has a lower one)."""
    if len(x) < 64:
        return 0.0
    spectrum = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    freq = np.fft.rfftfreq(len(x), 1 / rate)
    total = spectrum.sum()
    return float((freq * spectrum).sum() / total) if total > 0 else 0.0


class RoomSimulator:
    """Puts a mono voice into a space and a perspective and returns it as stereo (the voice panned, the room's reverb in two uncorrelated channels)."""

    def __init__(self, settings: SpaceSettings, rate: int, seed: int = 0):
        self.s, self.rate, self.seed = settings, rate, seed
        self._irs: dict[str, tuple[np.ndarray, np.ndarray]] = {}

    def impulse(self, name: str) -> tuple[np.ndarray, np.ndarray]:
        """Two impulse responses of the space (left, right): early reflections inside `early_ms` and a diffuse tail that falls by 60 dB in `rt60_s`, its highs damped, each of unit energy."""
        if name not in self._irs:
            self._irs[name] = tuple(self._build(self.s.spaces[name], channel) for channel in (0, 1))
        return self._irs[name]

    def _build(self, space: Space, channel: int) -> np.ndarray:
        rng = np.random.default_rng([self.seed, channel, int(space.rt60_s * 1000), int(space.early_ms)])
        length = max(8, int(min(space.rt60_s + 0.05, self.s.ir_seconds_max) * self.rate))
        t = np.arange(length) / self.rate
        tail = rng.standard_normal(length) * 10 ** (-3 * t / max(space.rt60_s, 1e-3))
        tail = shape(tail.astype(np.float32), self.rate, 40.0, min(space.damping_hz, self.rate / 2 - 100)).astype(np.float64)
        tail[:int(0.004 * self.rate)] = 0.0
        early = np.zeros(length)
        window = max(1, int(space.early_ms / 1000 * self.rate))
        for index in range(8):
            position = int(rng.uniform(0.0005, 1) * window) + int(0.003 * self.rate)
            if position < length:
                early[position] += rng.choice([-1.0, 1.0]) * db(space.early_gain_db) * 10 ** (-index * 0.15)
        ir = tail / max(np.sqrt((tail ** 2).sum()), 1e-9) + early
        return (ir / max(np.sqrt((ir ** 2).sum()), 1e-9)).astype(np.float32)

    def process(self, voice: np.ndarray, perspective: str, space: str, pan: float, noise_seed: int = 0) -> np.ndarray:
        view: Perspective = self.s.perspectives[perspective]
        eq = shape(voice, self.rate, view.highpass_hz, view.lowpass_hz, view.proximity_db)
        if view.drive:
            peak, k = max(float(np.abs(eq).max()), 1e-6), 1 + 4 * view.drive
            eq = (np.tanh(k * eq / peak) * peak / np.tanh(k)).astype(np.float32)
        if view.noise_db is not None:
            rms = float(np.sqrt((eq ** 2).mean())) if len(eq) else 0.0
            hiss = np.random.default_rng(noise_seed).standard_normal(len(eq)).astype(np.float32)
            eq = eq + shape(hiss, self.rate, 300.0, 3500.0) * rms * db(view.noise_db) * 3
        dry = eq * db(view.level_db)
        angle = (pan + 1) * np.pi / 4
        pre = int(view.distance_m / self.s.speed_of_sound_m_s * self.rate) if view.predelay else 0
        spec = self.s.spaces[space]
        if not view.send or spec.reverb_db <= -80:
            out = np.zeros((len(dry), 2), dtype=np.float32)
            out[:, 0], out[:, 1] = dry * np.cos(angle), dry * np.sin(angle)
            return out
        left_ir, right_ir = self.impulse(space)
        size = len(eq) + len(left_ir) - 1
        spectrum = np.fft.rfft(eq, size)
        gain = db(spec.reverb_db + view.send_scale_db)
        wet = np.stack([np.fft.irfft(spectrum * np.fft.rfft(ir, size), size) * gain for ir in (left_ir, right_ir)], axis=1).astype(np.float32)
        out = np.zeros((size + pre, 2), dtype=np.float32)
        out[pre:] += wet
        out[:len(dry), 0] += dry * np.cos(angle)
        out[:len(dry), 1] += dry * np.sin(angle)
        return out
