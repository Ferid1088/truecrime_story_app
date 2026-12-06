"""Mixing the timeline: independent mono signals per clip (cut, ducked where the plan says, placed in the room), summed onto a stereo master,
a limiter at the end. Everything is numbers in memory (numpy); ffmpeg only reads the takes and writes the mp3."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from app.audiodrama import media
from app.audiodrama.settings import LoudnessSettings, MixSettings, SpaceSettings
from app.audiodrama.space import RoomSimulator
from app.audiodrama.timeline import Bed, Clip, Timeline
from app.core.ai_config import ai_config


@dataclass
class MixReport:
    peak_before_limit: float
    limited_share: float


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
    def __init__(self, mix: MixSettings, seed: int = 0, loudness: LoudnessSettings | None = None, space: SpaceSettings | None = None):
        self.mix = mix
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
            gain = np.ones(len(out), dtype=np.float32)
            for start, end in speech:
                a, b = max(0, int((start - bed.start) * self.rate)), min(len(out), int((end - bed.start) * self.rate))
                if b > a:
                    gain[a:b] = db(-bed.duck_db)
            out *= smooth(gain, int(self.mix.duck_ramp_s * self.rate))
        return out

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
        return self._limit(master)

    def _limit(self, master: np.ndarray) -> tuple[np.ndarray, MixReport]:
        ceiling = self.mix.limiter_ceiling
        peak = np.abs(master).max(axis=1)
        top = float(peak.max()) if len(peak) else 0.0
        need = np.minimum(1.0, ceiling / np.maximum(peak, 1e-9))
        hot = np.nonzero(need < 1.0)[0]
        if len(hot) == 0:
            return master, MixReport(peak_before_limit=top, limited_share=0.0)
        width = max(2, int(0.005 * self.rate))
        floor = np.ones(len(peak), dtype=np.float32)
        for i in hot:
            lo, hi = max(0, i - width), min(len(peak), i + width + 1)
            np.minimum(floor[lo:hi], need[i], out=floor[lo:hi])
        gain = smooth(floor, width)
        return master * gain[:, None], MixReport(peak_before_limit=top, limited_share=float((gain < 0.999).mean()))

    def export(self, master: np.ndarray, path: str | Path) -> None:
        media.encode_mp3(master, path, self.rate, self.mix.mp3_kbps)
