"""Mixing the timeline: independent mono signals per clip (cut, ducked where the plan says, placed in the room), summed onto a stereo master over a continuous room tone,
a true-peak limiter at the end. Everything is numbers in memory (numpy); ffmpeg only reads the takes and writes the mp3."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from app.audiodrama import media
from app.audiodrama.limiter import TruePeakLimiter, smooth
from app.audiodrama.settings import (
    Checks,
    LoudnessSettings,
    MixSettings,
    SoundSettings,
    SpaceSettings,
)
from app.audiodrama.space import RoomSimulator, pink_block
from app.audiodrama.timeline import Bed, Clip, Timeline
from app.core.ai_config import ai_config


@dataclass
class MixReport:
    peak_before_limit: float             # the master's true peak (linear) before the limiter
    limited_share: float
    digital_gaps: list[tuple[float, float]] = field(default_factory=list)       # (start s, end s) of stretches of digital zero longer than the checks allow


VOICE_KINDS = ("voice", "walla")       # a background voice is a voice: normalised, in a space and a perspective; it never holds the speech intervals the beds duck under
ROOM_TONE_BLOCK_S = 20.0           # the room tone is one block of this length, repeated


def db(value: float) -> float:
    return 10 ** (value / 20)


class Mixer:
    def __init__(self, mix: MixSettings, seed: int = 0, loudness: LoudnessSettings | None = None, space: SpaceSettings | None = None,
                 sound: SoundSettings | None = None, checks: Checks | None = None):
        self.mix = mix
        self.sound = sound or ai_config.audiodrama_settings().sound
        self.checks = checks or ai_config.audiodrama_settings().checks
        self.seed = seed
        self.limiter = TruePeakLimiter(mix.sample_rate, mix.true_peak_db)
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
        if self.loudness is None or clip.kind not in VOICE_KINDS:
            return 0.0
        lufs, peak = self.measured(clip.path)
        if lufs is None:
            return 0.0
        gain = self.loudness.target_lufs - lufs
        return min(gain, self.loudness.true_peak_db - peak) if peak is not None else gain

    def voice_gain_db(self, clip: Clip) -> float:
        """The normalisation, then the role's trim and the tone's offset (the acted line keeps its relative level), the whole under the true-peak ceiling."""
        if self.loudness is None or clip.kind not in VOICE_KINDS:
            return 0.0
        gain = self.normalisation_db(clip) + self.loudness.role_trim_db.get(clip.track, 0.0) + self.loudness.tone_offsets_db.get(clip.tag, 0.0)
        peak = self.measured(clip.path)[1]
        return min(gain, self.loudness.true_peak_db - peak) if peak is not None else gain

    def duration(self, path: str) -> float:
        return len(self._file(path)) / self.rate

    # -- one clip ---------------------------------------------------------------------------------
    def signal(self, clip: Clip) -> np.ndarray:
        """The clip alone: mono, cut, ducked, at its level (a voice is put in its space by `voice`). It starts at clip.at."""
        hz = self.sound.spot_lowpass_hz
        data = self._soft_top(clip.path, hz) if hz and clip.kind == "sfx" else self._file(clip.path)
        first = int(clip.offset * self.rate)
        length = clip.cut_after if clip.cut_after is not None else clip.length
        out = data[first:first + int(length * self.rate)].copy()
        if clip.cut_after is not None:
            fade = min(len(out), int(self.mix.cut_fade_s * self.rate))
            if fade:
                out[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
        if clip.fade_in_s and len(out):
            ramp = min(len(out), int(clip.fade_in_s * self.rate))
            out[:ramp] *= np.linspace(clip.fade_in_from, 1.0, ramp, dtype=np.float32)
        if clip.fade_out_s and len(out):
            ramp = min(len(out), int(clip.fade_out_s * self.rate))
            out[-ramp:] *= np.linspace(1.0, 0.0, ramp, dtype=np.float32)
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
    def _soft_top(self, path: str, hz: float) -> np.ndarray:
        """A sound file with its top rolled off above `hz` (a zero-phase curve of two poles): the wind and the room of a bed carry their noise there, which the ear takes for tape hiss; kept per file."""
        key = f"{path}|{hz}"
        if key not in self._files:
            data = self._file(path)
            gain = 1.0 / (1.0 + (np.fft.rfftfreq(len(data), 1 / self.rate) / hz) ** 4)
            self._files[key] = np.fft.irfft(np.fft.rfft(data) * gain, len(data)).astype(np.float32)
        return self._files[key]

    def bed_signal(self, bed: Bed, speech: list[tuple[float, float]]) -> np.ndarray:
        hz = self.sound.bed_lowpass_hz
        data = self._soft_top(bed.path, hz) if hz and bed.kind != "music" else self._file(bed.path)
        need = int((bed.end - bed.start + (self.mix.bed_fade_s if bed.fade_out_s is None else 0.0)) * self.rate)
        out = self._looped(data, need)
        fade_in = min(len(out) // 2, int((self.mix.bed_fade_s if bed.fade_in_s is None else bed.fade_in_s) * self.rate))
        fade_out = min(len(out) // 2, int((self.mix.bed_fade_s if bed.fade_out_s is None else bed.fade_out_s) * self.rate))
        if fade_in:
            out[:fade_in] *= np.linspace(0.0, 1.0, fade_in, dtype=np.float32)
        if fade_out:
            out[-fade_out:] *= np.linspace(1.0, 0.0, fade_out, dtype=np.float32)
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
                if clip.kind in VOICE_KINDS:
                    add(self.voice(clip), clip.at)
                else:
                    put(self.signal(clip), clip.at, clip.pan)
        if only_track is None:
            speech = self.speech_intervals(timeline)
            for bed in timeline.beds:
                put(self.bed_signal(bed, speech), bed.start, 0.0)
            master += self.room_tone(size)
        return self._limit(self.master_gain(master) if only_track is None else master)

    def master_gain(self, master: np.ndarray) -> np.ndarray:
        """One gain over the whole master that brings its integrated loudness to the target (`loudness.master_*`); the takes inside keep their relation to each other."""
        if self.loudness is None:
            return master
        lufs = media.measure_samples(master, self.rate)[0]
        if lufs is None or abs(self.loudness.target_lufs - lufs) <= self.loudness.master_tolerance_lu:
            return master
        step = max(-self.loudness.master_gain_max_db, min(self.loudness.master_gain_max_db, self.loudness.target_lufs - lufs))
        return master * np.float32(db(step))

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

    def hf_dbfs(self, signal: np.ndarray, low_hz: float, high_hz: float, active_db: float = -90.0) -> float | None:
        """The RMS level (dBFS) of the band `low_hz`..`high_hz` of a signal (mono or stereo, averaged), over the 4096-sample blocks whose own level is above `active_db` (a layer is silent outside its scenes); None where
        no block is active. Measurement only."""
        mono = signal.mean(axis=1) if signal.ndim == 2 else signal
        block, powers = 4096, []
        freqs = np.fft.rfftfreq(block, 1 / self.rate)
        band = (freqs >= low_hz) & (freqs < high_hz)
        window = np.hanning(block)
        for first in range(0, len(mono) - block, block):
            piece = mono[first:first + block]
            if 20 * np.log10(np.sqrt(np.mean(piece.astype(np.float64) ** 2)) + 1e-12) < active_db:
                continue
            spectrum = np.abs(np.fft.rfft(piece * window)) ** 2 / (window ** 2).sum() / block
            powers.append(float(spectrum[band].sum() * 2))
        return None if not powers else float(10 * np.log10(np.mean(powers) + 1e-20))

    def noise_report(self, timeline: Timeline, master: np.ndarray) -> dict[str, float | None]:
        """Where the hiss of a mix comes from: the level (dBFS RMS, `checks.hiss_low_hz`..`hiss_high_hz`) of the room tone, of the beds, of the music and of the voices alone, and of the finished master in its
        pauses (windows with no voice at all). Measurement only; the QA check reads `master_pauses`."""
        check = self.checks
        size = len(master)
        speech = self.speech_intervals(timeline)
        speech_mask = np.zeros(size, dtype=bool)
        for start, end in speech:
            speech_mask[max(0, int(start * self.rate)):int(end * self.rate)] = True
        quiet = master[~speech_mask]
        beds, music = np.zeros(size, dtype=np.float32), np.zeros(size, dtype=np.float32)
        for bed in timeline.beds:
            piece = self.bed_signal(bed, speech)
            first = int(bed.start * self.rate)
            last = min(size, first + len(piece))
            target = music if bed.kind == "music" else beds
            target[first:last] += piece[:last - first]
        for clip in timeline.clips:
            if clip.kind == "music":
                piece = self.signal(clip)
                first = int(clip.at * self.rate)
                last = min(size, first + len(piece))
                music[first:last] += piece[:last - first]
        voices = np.zeros((size, 2), dtype=np.float32)
        for clip in timeline.voices():
            stereo = self.voice(clip)
            first = int(clip.at * self.rate)
            last = min(size, first + len(stereo))
            voices[first:last] += stereo[:last - first]
        low, high = check.hiss_low_hz, check.hiss_high_hz
        return {"room_tone": self.hf_dbfs(self.room_tone(size), low, high), "beds": self.hf_dbfs(beds, low, high, check.hiss_active_db), "music": self.hf_dbfs(music, low, high, check.hiss_active_db),
                "voices": self.hf_dbfs(voices, low, high, check.hiss_active_db), "master_pauses": self.hf_dbfs(quiet, low, high, check.hiss_active_db) if len(quiet) > 8192 else None}

    def beds_lufs_while_speaking(self, timeline: Timeline) -> float | None:
        """The loudness (LUFS) of the timeline's beds as mixed (ducked) counting only the moments someone speaks: what lies under the voices, not what plays in the pauses. Measurement only."""
        speech = self.speech_intervals(timeline)
        size = int(timeline.total * self.rate) + 1
        layer, window = np.zeros(size, dtype=np.float32), np.zeros(size, dtype=np.float32)
        for bed in timeline.beds:
            piece = self.bed_signal(bed, speech)
            first = int(bed.start * self.rate)
            last = min(size, first + len(piece))
            layer[first:last] += piece[:last - first]
        for start, end in speech:
            window[int(start * self.rate):int(end * self.rate)] = 1.0
        return media.measure_samples(layer * window, self.rate)[0]

    def room_tone(self, size: int) -> np.ndarray:
        """The room tone that runs under the whole mix at `noise_floor_db` (dBFS RMS): pink noise from a seeded block that is repeated (the two channels are offset), so that a silence is always a room."""
        block = pink_block(self.rate, ROOM_TONE_BLOCK_S, self.mix.noise_floor_db, self.seed * 1000 + 77, self.mix.noise_floor_lowpass_hz)
        index = np.arange(size)
        return np.stack([block[index % len(block)], block[(index + len(block) // 3) % len(block)]], axis=1)

    def true_peak(self, master: np.ndarray) -> np.ndarray:
        return self.limiter.true_peak(master)

    def _limit(self, master: np.ndarray) -> tuple[np.ndarray, MixReport]:
        """The master under the true-peak ceiling (the limiter's look-ahead gain), with what the report needs."""
        limited, top, share = self.limiter.limit(master)
        return limited, MixReport(peak_before_limit=top, limited_share=share, digital_gaps=self.digital_gaps(master))

    def digital_gaps(self, master: np.ndarray) -> list[tuple[float, float]]:
        """The stretches where both channels are digital zero (below `digital_zero_db`) for longer than `max_digital_zero_s`: (start, end) in seconds."""
        silent = np.abs(master).max(axis=1) < db(self.checks.digital_zero_db)
        edges = np.flatnonzero(np.diff(np.concatenate([[False], silent, [False]]).astype(np.int8)))
        return [(float(a / self.rate), float(b / self.rate)) for a, b in zip(edges[::2], edges[1::2], strict=True) if (b - a) / self.rate > self.checks.max_digital_zero_s]

    def export(self, master: np.ndarray, path: str | Path) -> None:
        media.encode_mp3(master, path, self.rate, self.mix.mp3_kbps)
