"""The voice matching chain on a folder of voice samples (the same sentence said by several voices): a table of the numbers before and after, the speech recogniser's lost words before and after (WPE
dereverb on and off), the true peaks, and the listening pairs for the owner (originals are never changed).
    PYTHONPATH=. .venv/bin/python scripts/audiodrama_match_samples.py --samples DIR --text "the sentence" --lang fa --work WORK [--out LISTENING_DIR] [--voices A,B,...]
A voice sample is `<Name>_<gender>_<id>.mp3`. WORK keeps the matched files (a different folder per run). Listening files (with --out): per voice `A Original`, `B Abgeglichen` (the matched take with the shared
room and room tone, the same for everybody), `C Kontrolle` (the original made equally loud, in the same room), `D` with the tone matched, `E` with WPE, and the voices in a row."""

from __future__ import annotations

import argparse
import difflib
import re
from pathlib import Path

import numpy as np

from app.audiodrama import media
from app.audiodrama.matching import MatchResult, VoiceMatcher, spread
from app.audiodrama.mixer import Mixer
from app.audiodrama.models import Take
from app.core.ai_config import ai_config

BAND_NAMES = ("<150", "150-500", "500-1k", "1-3k", "3-6k", "6-10k", ">10k")
PUNCTUATION = re.compile(r"[^\w\s‌]")


def words(text: str) -> list[str]:
    return PUNCTUATION.sub(" ", text.replace("‌", " ")).split()


def words_lost(reference: str, heard: str) -> float:
    """The share of the reference's words the transcript does not hold (in order, by sequence alignment)."""
    ref, hyp = words(reference), words(heard)
    matched = sum(block.size for block in difflib.SequenceMatcher(a=ref, b=hyp, autojunk=False).get_matching_blocks())
    return 1 - matched / max(1, len(ref))


def decay_db(x: np.ndarray, rate: int) -> float:
    """Median level 200 ms after a word's end (the loud stretch ends) relative to the level at its end: a trend of how much room the voice carries, not a measurement of a reverberation time."""
    frame = int(0.01 * rate)
    count = len(x) // frame
    env = 20 * np.log10(np.sqrt((x[:count * frame].astype(np.float64).reshape(count, frame) ** 2).mean(axis=1)) + 1e-9)
    loud = env > np.percentile(env, 95) - 20
    ends = np.where(loud[:-1] & ~loud[1:])[0]
    drops = [env[i + 20] - env[i] for i in ends if i + 21 < count]
    return float(np.median(drops)) if drops else float("nan")


def transcribe(samples: np.ndarray, rate: int, language: str, model) -> str:
    import subprocess

    from app.core.media_tools import ffmpeg_bin

    run = subprocess.run([ffmpeg_bin(), "-v", "error", "-f", "f32le", "-ac", "1", "-ar", str(rate), "-i", "-", "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
                         input=np.ascontiguousarray(samples, dtype=np.float32).tobytes(), capture_output=True, check=True)
    audio = np.frombuffer(run.stdout, dtype=np.float32)
    return " ".join(s.text.strip() for s in model.transcribe(audio, language=language, word_timestamps=False, condition_on_previous_text=False)[0])


VARIANTS = {"B Abgeglichen (wie konfiguriert)": {}, "D Abgeglichen mit Klangangleichung (EQ)": {"tone": True}, "E Abgeglichen mit WPE": {"dereverb": True}}


def run(samples: Path, voices: list[str], work: Path, cfg, stages: dict[str, bool]):
    """The chain as configured, with the given stages switched on or off (a copy of the config)."""
    cfg = cfg.model_copy(deep=True)
    for stage, on in stages.items():
        getattr(cfg.matching, stage).enabled = on
    files = {p.name.split("_")[0]: p for p in samples.glob("*.mp3")}
    rate = cfg.mix.sample_rate
    takes = {v: Take(v, str(files[v]), [], len(media.decode(files[v], rate)) / rate, v) for v in voices}
    matcher = VoiceMatcher(work, cfg)
    return matcher, matcher.match(takes, set(), with_before=True)


def table(matcher: VoiceMatcher, result, originals: dict[str, str], voices: list[str], model, text: str, language: str) -> dict:
    """The numbers per voice before and after, with the recogniser's lost words; what the listener hears of a matched take is the take with the shared room tone."""
    rate = matcher.rate
    print("voice      LUFS  pauses(re peak) decay200 | " + " ".join(f"{n:>7}" for n in BAND_NAMES) + " | words lost | true peak")
    losses = {}
    for tag, report in (("original", result.report.before), ("matched (with the shared room tone)", result.report.after)):
        print(tag)
        for v in voices:
            if report is result.report.before:
                x = media.decode(originals[v], rate)
            else:
                dry = media.decode(result.takes[v].path, rate)
                x = dry + np.tile(matcher._floor, int(np.ceil(len(dry) / len(matcher._floor))))[:len(dry)]
            loss = words_lost(text, transcribe(x, rate, language, model))
            losses.setdefault(tag, {})[v] = loss
            m = report[v]
            print(f"{v:9s} {m.lufs:6.1f} {m.floor_db:10.1f}      {decay_db(x, rate):8.1f} | " + " ".join(f"{b:7.1f}" for b in m.bands) + f" | {loss:9.1%} | {media.measure_samples(x, rate)[1]:6.1f}")
        sd = spread(report, result.report.voice_of, voices)
        print("sd over the voices: " + ", ".join(f"{k} {v:.2f}" for k, v in sd.items()))
    return losses


def listening(out: Path, matcher: VoiceMatcher, runs: dict[str, MatchResult], originals: dict[str, str], voices: list[str]) -> None:
    """Pairs for the owner: the original as ElevenLabs made it, the control (the original made equally loud, in the same room) and every variant of the chain placed in the same room with the same room tone.
    The shared room is the mixer's (default space, the same perspective for everybody)."""
    rate, cfg = matcher.rate, matcher.cfg
    mixer = Mixer(cfg.mix, cfg.seed, cfg.loudness)
    settings = cfg.space

    def placed(x: np.ndarray) -> np.ndarray:
        stereo = mixer.rooms.process(x, settings.default_perspective, settings.default_space, 0.0)
        stereo = np.concatenate([stereo, np.zeros((rate, 2), dtype=np.float32)])
        return mixer.limiter.limit(stereo + mixer.room_tone(len(stereo)))[0]

    out.mkdir(parents=True, exist_ok=True)
    gap = np.zeros((int(0.8 * rate), 2), dtype=np.float32)
    kinds: dict[str, list[np.ndarray]] = {"A Original (unveraendert)": [], "C Kontrolle (nur gleich laut, im selben Raum)": [], **{name: [] for name in runs}}
    for number, v in enumerate(voices, 1):
        original = media.decode(originals[v], rate)
        louder = original * np.float32(10 ** ((cfg.loudness.target_lufs - media.measure_samples(original, rate)[0]) / 20))
        made = {"A Original (unveraendert)": np.stack([original, original], axis=1), "C Kontrolle (nur gleich laut, im selben Raum)": placed(louder),
                **{name: placed(media.decode(result.takes[v].path, rate)) for name, result in runs.items()}}
        for name, stereo in made.items():
            media.encode_mp3(stereo, out / f"{number:02d} {v} - {name}.mp3", rate, cfg.mix.mp3_kbps)
            kinds[name] += [stereo, gap]
    for name, parts in kinds.items():
        media.encode_mp3(np.concatenate(parts), out / f"00 Alle nacheinander - {name}.mp3", rate, cfg.mix.mp3_kbps)


def main(args) -> None:
    from app.documentary.asr import FasterWhisperASR

    cfg = ai_config.audiodrama_settings()
    samples, work = Path(args.samples).expanduser(), Path(args.work)
    voices = args.voices.split(",") if args.voices else sorted({p.name.split("_")[0] for p in samples.glob("*.mp3")})
    originals = {p.name.split("_")[0]: str(p) for p in samples.glob("*.mp3")}
    model = FasterWhisperASR()._model(args.lang)
    runs = {}
    for label, stages in VARIANTS.items():
        print(f"\n=== {label}: stages {stages or 'as configured'} (configured: " + ", ".join(f"{s} {'on' if getattr(cfg.matching, s).enabled else 'off'}" for s in ("dereverb", "expander", "tone", "loudness")) + ") ===")
        matcher, result = run(samples, voices, work / label.split()[0], cfg, stages)
        runs[label] = (matcher, result, table(matcher, result, originals, voices, model, args.text, args.lang))
    for label, (_m, _r, losses) in runs.items():
        before, after = losses["original"], losses["matched (with the shared room tone)"]
        print(f"{label}: words lost before {np.mean(list(before.values())):.1%}, after {np.mean(list(after.values())):.1%} (limit: worse by at most {cfg.matching.checks.max_asr_loss_worsening:.0%})")
    if args.out:
        listening(Path(args.out).expanduser(), runs[next(iter(runs))][0], {label: r for label, (_m, r, _l) in runs.items()}, originals, voices)
        print(f"listening files in {args.out}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--samples", required=True)
    parser.add_argument("--text", required=True)
    parser.add_argument("--lang", default="fa")
    parser.add_argument("--work", required=True)
    parser.add_argument("--out")
    parser.add_argument("--voices")
    main(parser.parse_args())
