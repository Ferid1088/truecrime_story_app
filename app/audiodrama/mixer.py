"""Mixing the timeline: independent mono signals per clip (cut, ducked where the plan says, placed in the room), summed onto a stereo master over a continuous room tone,
a true-peak limiter at the end. Everything is numbers in memory (numpy); ffmpeg only reads the takes and writes the mp3."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from app.audiodrama import media
from app.audiodrama.settings import (
    Checks,
    LoudnessSettings,
    MixSettings,
    SoundSettings,
    SpaceSettings,
)
from app.audiodrama.space import RoomSimulator
from app.audiodrama.timeline import Bed, Clip, Timeline
from app.core.ai_config import ai_config


@dataclass
class MixReport:
    peak_before_limit: float             # the master's true peak (linear) before the limiter
    limited_share: float
    digital_gaps: list[tuple[float, float]] = field(default_factory=list)       # (start s, end s) of stretches of digital zero longer than the checks allow


TRUE_PEAK_TAPS = 32


def db(value: float) -> float:
    return 10 ** (value / 20)


def smooth(x: np.ndarray, width: int) -> np.ndarray:
    """A moving average of `width` samples (a running sum, linear in the length)."""
    if width <= 1:
        return x
    padded = np.concatenate([np.full(width // 2, x[0]), x, np.full(width - width // 2 - 1, x[-1])])
    total = np.cumsum(np.concatenate([[0.0], padded]))
    return ((total[width:] - total[:-width]) / width).astype(x.dtype)


class Mixer:
    def __init__(self, mix: MixSettings, seed: int = 0, loudness: LoudnessSettings | None = None, space: SpaceSettings | None = None,
                 sound: SoundSettings | None = None, checks: Checks | None = None):
        self.mix = mix
        self.sound = sound or ai_config.audiodrama_settings().sound
        self.checks = checks or ai_config.audiodrama_settings().checks
        self.seed = seed
        self.loudness = loudness          # None: the takes are mixed as they are
        self._measured: dict[str, tuple[float | None, float | None]] = {}
        self.rate = mix.sample_rate
        self._files: dict[str, np.ndarray] = {}
        self.rooms = RoomSimulator(space or ai_config.audiodrama_settings().space, mix.sample_rate, seed)

    def _file(self, path: str) -> np.ndarray:
        if path not in self._files:
            self._files[path] = media.decode(path, self.rate)
        return self._files[path]

    def measured(self, path: str) -> tuple[float | None, float | None]:
        """(LUFS, true peak dBTP) of a take's file, measured once."""
        if path not in self._measured:
            self._measured[path] = media.measure_loudness(path)
        return self._measured[path]

    def normalisation_db(self, clip: Clip) -> float:
        """The gain that brings the take to the target loudness, without its true peak passing the ceiling (0 where nothing can be measured or no target is set)."""
        if self.loudness is None or clip.kind != "voice":
            return 0.0
        lufs, peak = self.measured(clip.path)
        if lufs is None:
            return 0.0
        gain = self.loudness.target_lufs - lufs
        return min(gain, self.loudness.true_peak_db - peak) if peak is not None else gain

    def voice_gain_db(self, clip: Clip) -> float:
        """The normalisation, then the role's trim and the tone's offset (the acted line keeps its relative level), the whole under the true-peak ceiling."""
        if self.loudness is None or clip.kind != "voice":
            return 0.0
        gain = self.normalisation_db(clip) + self.loudness.role_trim_db.get(clip.track, 0.0) + self.loudness.tone_offsets_db.get(clip.tag, 0.0)
        peak = self.measured(clip.path)[1]
        return min(gain, self.loudness.true_peak_db - peak) if peak is not None else gain

    def duration(self, path: str) -> float:
        return len(self._file(path)) / self.rate

    # -- one clip ---------------------------------------------------------------------------------
    def signal(self, clip: Clip) -> np.ndarray:
        """The clip alone: mono, cut, ducked, at its level (a voice is put in its space by `voice`). It starts at clip.at."""
        data = self._file(clip.path)
        first = int(clip.offset * self.rate)
        length = clip.cut_after if clip.cut_after is not None else clip.length
        out = data[first:first + int(length * self.rate)].copy()
        if clip.cut_after is not None:
            fade = min(len(out), int(self.mix.cut_fade_s * self.rate))
            if fade:
                out[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
        out *= db(clip.gain_db + self.voice_gain_db(clip))
        if clip.ducks:
            gain = np.ones(len(out), dtype=np.float32)
            for start, end, drop in clip.ducks:
                a, b = max(0, int((start - clip.at) * self.rate)), min(len(out), int((end - clip.at) * self.rate))
                if b > a:
                    gain[a:b] = db(-drop)
            out *= smooth(gain, int(self.mix.duck_ramp_s * self.rate))
        return out

    def voice(self, clip: Clip) -> np.ndarray:
        """A voice in its space and perspective, as stereo from the listening point (it starts at clip.at; the room's tail runs on after the voice)."""
        settings = self.rooms.s
        return self.rooms.process(self.signal(clip), clip.perspective or settings.default_perspective, clip.space or settings.default_space, clip.pan,
                                  noise_seed=int(hashlib.sha256(clip.ref.encode()).hexdigest()[:8], 16))

    # -- a bed ------------------------------------------------------------------------------------
    def bed_signal(self, bed: Bed, speech: list[tuple[float, float]]) -> np.ndarray:
        data = self._file(bed.path)
        need = int((bed.end - bed.start) * self.rate) + int(self.mix.bed_fade_s * self.rate)
        out = self._looped(data, need)
        fade = min(len(out) // 2, int(self.mix.bed_fade_s * self.rate))
        if fade:
            out[:fade] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)
            out[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
        out *= db(bed.gain_db)
        if bed.duck_db > 0 and speech:
            out *= self.duck_envelope(speech, bed.start, len(out), bed.duck_db)
        return out

    def duck_envelope(self, speech: list[tuple[float, float]], origin: float, length: int, drop_db: float) -> np.ndarray:
        """The gain of something turned down by `drop_db` while someone speaks: it falls over `attack_s` ending where the speech starts and rises over `release_s` from where it ends (a raised cosine),
        so a bed gives way a moment before the voice and returns slowly. `origin` is the clock time of sample 0."""
        duck = self.sound.duck
        low = db(-drop_db)
        gain = np.ones(length, dtype=np.float32)
        for start, end in speech:
            first, last = (start - duck.attack_s - origin) * self.rate, (end + duck.release_s - origin) * self.rate
            a, b = max(0, int(first)), min(length, int(last) + 1)
            if b <= a:
                continue
            t = np.arange(a, b)
            down = np.clip((t - first) / (duck.attack_s * self.rate), 0.0, 1.0)
            up = np.clip((last - t) / (duck.release_s * self.rate), 0.0, 1.0)
            shape = 0.5 - 0.5 * np.cos(np.pi * np.minimum(down, up))
            np.minimum(gain[a:b], (1 - shape * (1 - low)).astype(np.float32), out=gain[a:b])
        return gain

    def _looped(self, data: np.ndarray, need: int) -> np.ndarray:
        if len(data) >= need:
            return data[:need].copy()
        cross = min(len(data) // 4, int(self.mix.loop_crossfade_s * self.rate))
        out = data.copy()
        while len(out) < need:
            if cross:
                ramp = np.linspace(0.0, 1.0, cross, dtype=np.float32)
                out[-cross:] = out[-cross:] * (1 - ramp) + data[:cross] * ramp
                out = np.concatenate([out, data[cross:]])
            else:
                out = np.concatenate([out, data])
        return out[:need]

    # -- the master -------------------------------------------------------------------------------
    @staticmethod
    def speech_intervals(timeline: Timeline) -> list[tuple[float, float]]:
        spans = sorted((c.at, c.end) for c in timeline.voices())
        merged: list[list[float]] = []
        for start, end in spans:
            if merged and start <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        return [(a, b) for a, b in merged]

    def render(self, timeline: Timeline, only_track: str | None = None) -> tuple[np.ndarray, MixReport]:
        size = int(timeline.total * self.rate) + 1
        master = np.zeros((size, 2), dtype=np.float32)

        def put(signal: np.ndarray, at: float, pan: float) -> None:
            first = int(at * self.rate)
            last = min(size, first + len(signal))
            if last <= first:
                return
            angle = (pan + 1) * np.pi / 4
            piece = signal[:last - first]
            master[first:last, 0] += piece * np.cos(angle)
            master[first:last, 1] += piece * np.sin(angle)

        def add(stereo: np.ndarray, at: float) -> None:
            first = int(at * self.rate)
            last = min(size, first + len(stereo))
            if last > first:
                master[first:last] += stereo[:last - first]

        for clip in timeline.clips:
            if only_track is None or clip.track == only_track:
                if clip.kind == "voice":
                    add(self.voice(clip), clip.at)
                else:
                    put(self.signal(clip), clip.at, clip.pan)
        if only_track is None:
            speech = self.speech_intervals(timeline)
            for bed in timeline.beds:
                put(self.bed_signal(bed, speech), bed.start, 0.0)
            master += self.room_tone(size)
        return self._limit(master)

    def layer_levels(self, timeline: Timeline) -> dict[str, float | None]:
        """The loudness (LUFS) of the voices alone as the listener hears them (in their rooms), of the beds alone as mixed (ducked under speech) and with no duck, and the beds' distance under the voices
        in LU. Measurement only: the room tone of the master is not part of any layer."""
        speech = self.speech_intervals(timeline)
        size = int(timeline.total * self.rate) + 1

        def bed_layer(duck: bool) -> np.ndarray:
            layer = np.zeros(size, dtype=np.float32)
            for bed in timeline.beds:
                piece = self.bed_signal(bed if duck else Bed(**{**bed.__dict__, "duck_db": 0.0}), speech)
                first = int(bed.start * self.rate)
                last = min(size, first + len(piece))
                layer[first:last] += piece[:last - first]
            return layer

        voice_master = np.zeros((size, 2), dtype=np.float32)
        for clip in timeline.voices():
            stereo = self.voice(clip)
            first = int(clip.at * self.rate)
            last = min(size, first + len(stereo))
            voice_master[first:last] += stereo[:last - first]
        voice_lufs = media.measure_samples(voice_master, self.rate)[0]
        ducked, plain = media.measure_samples(bed_layer(True), self.rate)[0], media.measure_samples(bed_layer(False), self.rate)[0]
        under = lambda bed: None if bed is None or voice_lufs is None else bed - voice_lufs      # noqa: E731
        return {"voices_lufs": voice_lufs, "beds_lufs": ducked, "beds_unducked_lufs": plain, "beds_lu_under_voices": under(ducked), "beds_unducked_lu_under_voices": under(plain)}

    def room_tone(self, size: int) -> np.ndarray:
        """The room tone that runs under the whole mix at `noise_floor_db` (dBFS RMS): pink noise from a seeded block that is repeated (the two channels are offset), so that a silence is always a room."""
        block = 20 * self.rate
        white = np.random.default_rng([self.seed, 77]).standard_normal(block)
        spectrum = np.fft.rfft(white)
        weight = np.arange(len(spectrum), dtype=np.float64)
        weight[0] = 1.0
        pink = np.fft.irfft(spectrum / np.sqrt(weight), block)
        pink = (pink / np.sqrt(np.mean(pink ** 2)) * db(self.mix.noise_floor_db)).astype(np.float32)
        index = np.arange(size)
        return np.stack([pink[index % block], pink[(index + block // 3) % block]], axis=1)

    def true_peak(self, master: np.ndarray) -> np.ndarray:
        """The peak of every sample frame as a listener's converter would reconstruct it: the sample peak, and where a sample is within 6 dB of the ceiling the peak of the signal between the samples
        (4x oversampling by a windowed-sinc interpolator, ITU-R BS.1770 style)."""
        peak = np.abs(master).max(axis=1)
        ceiling = db(self.mix.true_peak_db)
        near = np.nonzero(peak > ceiling * db(-6.0))[0]
        if len(near) == 0:
            return peak
        half = TRUE_PEAK_TAPS // 2
        offsets = np.arange(-half + 1, half + 1)
        window = np.kaiser(TRUE_PEAK_TAPS, 6.0)
        kernels = np.stack([np.sinc(offsets - phase) * window for phase in (0.25, 0.5, 0.75)])            # (3, taps): the points between the samples
        padded = np.pad(master, ((half, half), (0, 0)))
        out = peak.copy()
        for start in range(0, len(near), 50_000):
            idx = near[start:start + 50_000]
            frames = np.lib.stride_tricks.sliding_window_view(padded, TRUE_PEAK_TAPS, axis=0)[idx + 1]      # (n, 2, taps), taps run from idx - half + 1
            between = np.abs(np.einsum("ncs,ps->npc", frames, kernels)).max(axis=(1, 2))
            out[idx] = np.maximum(out[idx], between)
        return out

    def _limit(self, master: np.ndarray) -> tuple[np.ndarray, MixReport]:
        """A look-ahead limiter against the true-peak ceiling: the gain falls ahead of every hot sample and returns smoothly, so a peak never passes the ceiling and the signal is not clipped."""
        ceiling = db(self.mix.true_peak_db)
        peak = self.true_peak(master)
        top = float(peak.max()) if len(peak) else 0.0
        gaps = self.digital_gaps(master)
        if top <= ceiling:
            return master, MixReport(peak_before_limit=top, limited_share=0.0, digital_gaps=gaps)
        width = max(2, int(0.005 * self.rate))
        need = np.minimum(1.0, ceiling / np.maximum(peak, 1e-9)).astype(np.float32)
        floor = need.copy()
        for hot in np.nonzero(need < 1.0)[0]:
            lo, hi = max(0, hot - width), min(len(peak), hot + width + 1)
            np.minimum(floor[lo:hi], need[hot], out=floor[lo:hi])
        gain = smooth(floor, width)
        return master * gain[:, None], MixReport(peak_before_limit=top, limited_share=float((gain < 0.999).mean()), digital_gaps=gaps)

    def digital_gaps(self, master: np.ndarray) -> list[tuple[float, float]]:
        """The stretches where both channels are digital zero (below `digital_zero_db`) for longer than `max_digital_zero_s`: (start, end) in seconds."""
        silent = np.abs(master).max(axis=1) < db(self.checks.digital_zero_db)
        edges = np.flatnonzero(np.diff(np.concatenate([[False], silent, [False]]).astype(np.int8)))
        return [(float(a / self.rate), float(b / self.rate)) for a, b in zip(edges[::2], edges[1::2], strict=True) if (b - a) / self.rate > self.checks.max_digital_zero_s]

    def export(self, master: np.ndarray, path: str | Path) -> None:
        media.encode_mp3(master, path, self.rate, self.mix.mp3_kbps)
