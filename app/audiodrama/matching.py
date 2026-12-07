"""Voice matching: the voices of a cast come from a text-to-speech model that gives each one its own room, noise floor and tonal colour, so a scene of several voices sounds like several places. Before the one room
of the scene is added (the mixer), every take goes through a fixed chain, in this order: dereverb (WPE), the pause floor taken out (expander), the tone pulled toward the cast's mean (zero-phase curve per voice),
the loudness. The stored takes are never changed: a matched take is a new file named by a hash of the matching settings, the voice's curve and the original take.

Everything is numbers in memory (numpy); ffmpeg reads the takes and measures the loudness. Sounds that the sound model made (a laugh, a sigh inside a take) are never gated or dereverbed: they are given back
unchanged (their places are in the take's json)."""

from __future__ import annotations

import hashlib
import json
import statistics
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from app.audiodrama import media
from app.audiodrama.limiter import TruePeakLimiter
from app.audiodrama.models import Take
from app.audiodrama.settings import AudioDramaConfig, Dereverb, Expander, Tone
from app.audiodrama.space import pink_block
from app.core.ai_config import ai_config

MATCHING_VERSION = 1             # a change of the chain's code that changes its output bumps this: every matched take is then made anew (and an approval is void)
STAGES = ("dereverb", "expander", "tone", "loudness")
PROFILE_FLOOR_SEED = 4177        # the seed of the room tone the pause floor is measured with (the same for every voice: it stands for the one room)
WPE_FREQUENCIES_PER_BATCH = 64
WPE_REGULARISATION = 1e-6


def db(value: float) -> float:
    return 10 ** (value / 20)


def level_db(x: np.ndarray) -> float:
    return 20 * float(np.log10(np.sqrt(np.mean(x.astype(np.float64) ** 2)) + 1e-12))


def spans_to_mask(spans: list[tuple[float, float]], size: int, rate: int, fade_s: float) -> np.ndarray:
    """1.0 inside the spans (seconds), 0.0 outside, with a linear fade of `fade_s` at the edges: where a sound of the sound model stands."""
    mask = np.zeros(size, dtype=np.float32)
    for start, end in spans:
        mask[max(0, int(start * rate)):min(size, int(end * rate))] = 1.0
    width = int(fade_s * rate)
    if width > 1 and spans:
        mask = np.convolve(np.pad(mask, width, mode="edge"), np.ones(width) / width, mode="same")[width:-width].astype(np.float32)
    return mask


class Dereverberator:
    """Single-channel WPE (weighted prediction error, Nakatani et al. 2010; Drude et al. 2018): per frequency, the late reverberation is predicted from `taps` frames that lie `delay` frames back, with the
    weights of the iterated estimate of the clean speech's power, and subtracted. A mild effect on one channel; it never changes the length."""

    def __init__(self, settings: Dereverb):
        self.s = settings

    def process(self, x: np.ndarray) -> np.ndarray:
        if not self.s.enabled or len(x) < self.s.fft:
            return x
        spectrum, size = self._stft(x)
        estimate = np.empty_like(spectrum)
        for first in range(0, spectrum.shape[0], WPE_FREQUENCIES_PER_BATCH):
            estimate[first:first + WPE_FREQUENCIES_PER_BATCH] = self._wpe(spectrum[first:first + WPE_FREQUENCIES_PER_BATCH])
        return self._istft(estimate, size)

    def _wpe(self, y: np.ndarray) -> np.ndarray:
        """y: (frequencies, frames) complex. Returns the dereverbed frames."""
        s = self.s
        frames = y.shape[1]
        lagged = np.zeros((y.shape[0], frames, s.taps), dtype=y.dtype)
        for k in range(s.taps):
            shift = s.delay + k
            if shift < frames:
                lagged[:, shift:, k] = y[:, :frames - shift]
        floor = WPE_REGULARISATION * float(np.mean(np.abs(y) ** 2)) + 1e-30
        estimate = y
        for _ in range(s.iterations):
            weight = 1.0 / np.maximum(np.abs(estimate) ** 2, floor)
            correlation = np.einsum("ftk,ftl,ft->fkl", lagged.conj(), lagged, weight)
            cross = np.einsum("ftk,ft,ft->fk", lagged.conj(), y, weight)
            correlation += WPE_REGULARISATION * np.trace(correlation, axis1=1, axis2=2).real[:, None, None] / s.taps * np.eye(s.taps)
            filters = np.linalg.solve(correlation, cross[..., None])[..., 0]
            estimate = y - np.einsum("ftk,fk->ft", lagged, filters)
        return estimate

    def _stft(self, x: np.ndarray) -> tuple[np.ndarray, int]:
        n, hop = self.s.fft, self.s.hop
        padded = np.pad(x.astype(np.float64), (n - hop, n))
        frames = 1 + (len(padded) - n) // hop
        view = np.lib.stride_tricks.sliding_window_view(padded, n)[::hop][:frames]
        return np.fft.rfft(view * np.hanning(n + 1)[:-1], axis=1).T, len(x)

    def _istft(self, spectrum: np.ndarray, size: int) -> np.ndarray:
        n, hop = self.s.fft, self.s.hop
        window = np.hanning(n + 1)[:-1]
        frames = np.fft.irfft(spectrum.T, n, axis=1) * window
        out = np.zeros((frames.shape[0] - 1) * hop + n)
        norm = np.zeros_like(out)
        for index, frame in enumerate(frames):
            out[index * hop:index * hop + n] += frame
            norm[index * hop:index * hop + n] += window ** 2
        out = out / np.maximum(norm, 1e-9)
        return out[n - hop:n - hop + size].astype(np.float32)


class PauseExpander:
    """The take's own floor (the hiss, hum or room a voice keeps in its pauses) pulled down, so that the one room tone of the mix is the only floor there is."""

    def __init__(self, settings: Expander):
        self.s = settings

    def process(self, x: np.ndarray, rate: int) -> np.ndarray:
        if not self.s.enabled:
            return x
        frame = max(1, int(self.s.envelope_ms / 1000 * rate))
        count = len(x) // frame
        if count < 3:
            return x
        envelope = 20 * np.log10(np.sqrt((x[:count * frame].astype(np.float64).reshape(count, frame) ** 2).mean(axis=1)) + 1e-9)
        threshold = float(np.percentile(envelope, self.s.peak_percentile)) - self.s.threshold_db_under_peak
        drop = -np.minimum(self.s.max_depth_db, np.maximum(0.0, threshold - envelope) * (self.s.slope - 1.0))
        width = max(1, int(round(self.s.smooth_ms / self.s.envelope_ms)))
        if width > 1:
            drop = np.convolve(np.pad(drop, width, mode="edge"), np.ones(width) / width, mode="same")[width:-width]
        centres = (np.arange(count) + 0.5) * frame
        gain = np.interp(np.arange(len(x)), centres, drop)
        return (x * 10 ** (gain / 20)).astype(np.float32)


class ToneMatcher:
    """Band levels, the correction toward a target and the zero-phase curve that applies it."""

    def __init__(self, settings: Tone):
        self.s = settings
        edges = settings.bands_hz
        self.centres = np.array([(a + b) / 2 for a, b in zip(edges[:-1], edges[1:], strict=True)])

    def band_levels(self, x: np.ndarray, rate: int) -> np.ndarray:
        """The level of each band in dB, relative to the reference band: a Welch average of Hann frames, so that a take's loud frames decide (its pauses add little power)."""
        n = self.s.fft
        padded = x.astype(np.float64) if len(x) >= n else np.pad(x.astype(np.float64), (0, n - len(x)))
        frames = np.lib.stride_tricks.sliding_window_view(padded, n)[::n // 2]
        power = (np.abs(np.fft.rfft(frames * np.hanning(n), axis=1)) ** 2).mean(axis=0)
        freq = np.fft.rfftfreq(n, 1 / rate)
        edges = self.s.bands_hz
        levels = np.array([10 * np.log10(power[(freq >= a) & (freq < b)].sum() + 1e-14) for a, b in zip(edges[:-1], edges[1:], strict=True)])
        return levels - levels[self.s.reference_band]

    def correction(self, profile: np.ndarray, target: np.ndarray, keep: float) -> np.ndarray:
        """dB per band that moves a voice's profile toward the target: clamped, then weighted by the share of its character it does not keep."""
        return np.clip(target - profile, -self.s.max_correction_db, self.s.max_correction_db) * (1.0 - keep)

    def keep_of(self, voice_id: str, narrator: bool) -> float:
        if narrator:
            return self.s.narrator_keep_character
        return self.s.keep_character_by_voice.get(voice_id, self.s.keep_character)

    def process(self, x: np.ndarray, rate: int, correction: np.ndarray) -> np.ndarray:
        if not self.s.enabled:
            return x
        size = 1 << (len(x) - 1).bit_length()
        freq = np.fft.rfftfreq(size, 1 / rate)
        curve = np.interp(np.log(np.maximum(freq, 20.0)), np.log(np.maximum(self.centres, 20.0)), correction)
        gain = 10 ** (curve / 20) / np.sqrt(1 + (self.s.highpass_hz / np.maximum(freq, 1e-3)) ** (2 * self.s.highpass_order))
        return np.fft.irfft(np.fft.rfft(x, size) * gain, size)[:len(x)].astype(np.float32)


@dataclass
class TakeMetrics:
    """What a take sounds like in numbers: loudness, the level of its pauses under its peak (with the shared room tone added, as the listener hears it), the share of exact digital zero, the band levels."""

    lufs: float | None
    floor_db: float
    zero_share: float
    bands: list[float]


@dataclass
class MatchReport:
    """Per line: the metrics before and after; per voice: the correction that was applied; the target of the cast."""

    before: dict[str, TakeMetrics] = field(default_factory=dict)
    after: dict[str, TakeMetrics] = field(default_factory=dict)
    voice_of: dict[str, str] = field(default_factory=dict)
    corrections: dict[str, list[float]] = field(default_factory=dict)
    target: list[float] = field(default_factory=list)


@dataclass
class MatchResult:
    takes: dict[str, Take]
    report: MatchReport


def matching_hash(cfg: AudioDramaConfig) -> str:
    """The hash of everything that decides a matched take except the take itself: the matching settings, the target loudness and ceiling the loudness stage uses, the sample rate, the code version."""
    payload = {"matching": cfg.matching.model_dump(), "loudness": [cfg.loudness.target_lufs, cfg.loudness.true_peak_db], "rate": cfg.mix.sample_rate, "version": MATCHING_VERSION}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


class VoiceMatcher:
    def __init__(self, work: Path, cfg: AudioDramaConfig | None = None):
        self.cfg = cfg or ai_config.audiodrama_settings()
        self.s = self.cfg.matching
        self.rate = self.cfg.mix.sample_rate
        self.dir = work / "matching"
        self.dereverb, self.expander, self.tone = Dereverberator(self.s.dereverb), PauseExpander(self.s.expander), ToneMatcher(self.s.tone)
        self.limiter = TruePeakLimiter(self.rate, self.cfg.loudness.true_peak_db)
        self.hash = matching_hash(self.cfg)
        self._floor = pink_block(self.rate, 10.0, self.cfg.mix.noise_floor_db, PROFILE_FLOOR_SEED, self.cfg.mix.noise_floor_lowpass_hz)

    # -- the chain ---------------------------------------------------------------------------------
    @staticmethod
    def sounds_of(path: str) -> list[tuple[float, float]]:
        """Where the sound model's sounds stand in a take (seconds), from the take's json: they are never changed by the chain."""
        meta = Path(path).with_suffix(".json")
        if not meta.exists():
            return []
        return [(row["start"], row["end"]) for row in json.loads(meta.read_text(encoding="utf-8")).get("segments", []) if row.get("kind") == "sound"]

    def clean(self, path: str) -> tuple[np.ndarray, np.ndarray]:
        """(the take after dereverb and expander, its band levels): kept in the work folder under the hash of those two settings and the take, so that the tone target may change without doing it again."""
        key = hashlib.sha256(json.dumps([self.s.dereverb.model_dump(), self.s.expander.model_dump(), self.rate, MATCHING_VERSION, Path(path).name], sort_keys=True).encode()).hexdigest()[:20]
        audio, bands = self.dir / f"clean_{key}.wav", self.dir / f"clean_{key}.json"
        if audio.exists() and bands.exists():
            return media.decode(audio, self.rate), np.array(json.loads(bands.read_text())["bands"])
        original = media.decode(path, self.rate)
        protect = spans_to_mask(self.sounds_of(path), len(original), self.rate, self.s.dereverb.protect_fade_ms / 1000)
        cleaned = self.dereverb.process(original)
        cleaned = self._give_back(cleaned, original, protect)
        gated = self.expander.process(cleaned, self.rate)
        cleaned = self._give_back(gated, cleaned, protect)
        vector = self.tone.band_levels(cleaned, self.rate)
        media.encode_wav(cleaned, audio, self.rate)
        bands.write_text(json.dumps({"bands": [float(v) for v in vector]}), encoding="utf-8")
        return cleaned, vector

    @staticmethod
    def _give_back(processed: np.ndarray, original: np.ndarray, protect: np.ndarray) -> np.ndarray:
        if not protect.any():
            return processed
        return (processed * (1 - protect) + original * protect).astype(np.float32)

    def finish(self, x: np.ndarray, correction: np.ndarray) -> np.ndarray:
        """Tone, then loudness: the take at the drama's target loudness; the few peaks that would pass the true-peak ceiling are limited (a quiet voice with sharp peaks reaches the target all the same)."""
        x = self.tone.process(x, self.rate, correction)
        if not self.s.loudness.enabled:
            return x
        lufs = media.measure_samples(x, self.rate)[0]
        if lufs is None or lufs <= media.ABSOLUTE_GATE_LUFS:
            raise media.MediaError("a take has no measurable loudness after the matching chain")
        louder = (x * np.float32(db(self.cfg.loudness.target_lufs - lufs)))[:, None]
        return self.limiter.limit(louder)[0][:, 0].astype(np.float32)

    # -- the cast ------------------------------------------------------------------------------------
    def profiles(self, rows: dict[str, tuple[str, str, bool]], vectors: dict[str, np.ndarray], seconds: dict[str, float]) -> tuple[dict[str, np.ndarray], np.ndarray]:
        """(each voice's band levels, the cast's target): a voice's levels are the median over its takes that are long enough; the target is the mean over the voices of the cast (the narrator is not in it)."""
        by_voice: dict[str, list[str]] = {}
        for line, (_path, voice, _narrator) in rows.items():
            by_voice.setdefault(voice, []).append(line)
        profiles = {}
        for voice, lines in by_voice.items():
            long_enough = [line for line in lines if seconds[line] >= self.s.tone.profile_min_seconds] or lines
            profiles[voice] = np.median(np.stack([vectors[line] for line in long_enough]), axis=0)
        cast = [voice for voice, lines in by_voice.items() if not rows[lines[0]][2]] or list(by_voice)
        return profiles, np.mean(np.stack([profiles[voice] for voice in cast]), axis=0)

    def match(self, takes: dict[str, Take], narrator_lines: set[str], measure: bool = False, with_before: bool = False) -> MatchResult:
        """Every take through the chain. `narrator_lines`: the lines the narrator speaks. Returns the takes with the matched files' paths (words and durations are the originals': the chain never moves a word)
        and the report: the voices' corrections and target, with `measure` the metrics after, with `with_before` also those of the original takes."""
        report = MatchReport()
        if not self.s.enabled:
            return MatchResult(dict(takes), report)
        self.dir.mkdir(parents=True, exist_ok=True)
        rows = {line: (take.path, take.voice_id, line in narrator_lines) for line, take in takes.items()}
        vectors, seconds = {}, {}
        for line, (path, _voice, _narrator) in rows.items():
            _cleaned, vectors[line] = self.clean(path)
            seconds[line] = takes[line].duration
        profiles, target = self.profiles(rows, vectors, seconds)
        report.target = [float(v) for v in target]
        voice_narrator = {voice: narrator for _path, voice, narrator in rows.values()}
        corrections = {voice: self.tone.correction(profile, target, self.tone.keep_of(voice, voice_narrator[voice])) for voice, profile in profiles.items()}
        report.corrections = {voice: [float(v) for v in c] for voice, c in corrections.items()}
        matched = {}
        for line, take in takes.items():
            voice = take.voice_id
            key = hashlib.sha256(json.dumps([self.hash, Path(take.path).name, [round(float(v), 1) for v in corrections[voice]]]).encode()).hexdigest()[:20]
            target_file = self.dir / f"matched_{key}.wav"
            if not target_file.exists():
                media.encode_wav(self.finish(self.clean(take.path)[0], corrections[voice]), target_file, self.rate)
            matched[line] = replace(take, path=str(target_file))
            report.voice_of[line] = voice
            if measure or with_before:
                report.after[line] = self.metrics(media.decode(target_file, self.rate), shared_floor=True)
            if with_before:
                report.before[line] = self.metrics(media.decode(take.path, self.rate), shared_floor=False)
        return MatchResult(matched, report)

    # -- the metrics -------------------------------------------------------------------------------------
    def metrics(self, x: np.ndarray, shared_floor: bool) -> TakeMetrics:
        """A take in numbers. With `shared_floor` the room tone every voice sits in is added first, as the mix does: the pauses are then measured as the listener hears them."""
        if shared_floor:
            floor = np.tile(self._floor, int(np.ceil(len(x) / len(self._floor))))[:len(x)]
            x = x + floor
        frame = max(1, int(0.01 * self.rate))
        count = len(x) // frame
        envelope = 20 * np.log10(np.sqrt((x[:count * frame].astype(np.float64).reshape(count, frame) ** 2).mean(axis=1)) + 1e-9)
        peak = float(np.percentile(envelope, self.s.expander.peak_percentile))
        pauses = envelope[envelope < peak - self.s.checks.gap_below_peak_db]
        if len(pauses) == 0:                                          # every pause is louder than the threshold (a voice with a loud floor): its quietest tenth stands for the pauses
            pauses = envelope[envelope <= np.percentile(envelope, 10)]
        zero_share = float((np.abs(x[:count * frame].reshape(count, frame)).max(axis=1) == 0.0).mean())
        return TakeMetrics(lufs=media.measure_samples(x, self.rate)[0], floor_db=float(np.median(pauses)) - peak, zero_share=zero_share,
                           bands=[float(v) for v in self.tone.band_levels(x, self.rate)])


def spread(metrics: dict[str, TakeMetrics], voice_of: dict[str, str], lines: list[str]) -> dict[str, float] | None:
    """The standard deviation over the voices of the given lines (each voice by the median of its takes): loudness, pause floor, every band. None when fewer than two voices speak."""
    by_voice: dict[str, list[TakeMetrics]] = {}
    for line in lines:
        if line in metrics:
            by_voice.setdefault(voice_of[line], []).append(metrics[line])
    if len(by_voice) < 2:
        return None
    voices = [{"lufs": statistics.median(m.lufs for m in rows if m.lufs is not None), "floor": statistics.median(m.floor_db for m in rows),
               "bands": np.median(np.array([m.bands for m in rows]), axis=0)} for rows in by_voice.values()]
    sd = lambda values: float(np.std(values))      # noqa: E731
    return {"loudness": sd([v["lufs"] for v in voices]), "floor": sd([v["floor"] for v in voices]),
            **{f"band_{i}": sd([v["bands"][i] for v in voices]) for i in range(len(voices[0]["bands"]))}}
