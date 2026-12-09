"""The sound, the subtitles and the labels of a Short that is cut from a film: the film's own audio between two seconds (short fades at both ends), a pause, then the narrator's closing line in the language's
narrator voice (the engagement voice: made once per text, kept, never paid twice)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from app.core.ai_config import ai_config
from app.core.media_tools import ffmpeg_bin
from app.documentary import audio as A
from app.engagement.voice import CtaVoice
from app.shortform import voiced as V
from app.shortform.character.settings import settings as character_settings
from app.shortform.turns import closing_text


def cut_audio(film_audio: Path, start: float, end: float, closing: Path, out: Path) -> tuple[float, float]:
    """The Short's sound: the film's audio from `start` to `end`, a pause, the closing line. Returns (the length in seconds, the second where the closing line starts)."""
    fade, gap = character_settings().seconds.fade, ai_config.short_form.turns.closing_gap_seconds
    length = end - start
    graph = (f"[0:a]atrim={start:.3f}:{end:.3f},asetpts=PTS-STARTPTS,afade=t=in:d={fade},afade=t=out:st={length - fade:.3f}:d={fade},aformat=sample_rates=48000:channel_layouts=stereo[a];"
             f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo,adelay={round(gap * 1000)}:all=1[b];[a][b]concat=n=2:v=0:a=1[out]")
    subprocess.run([ffmpeg_bin() or "ffmpeg", "-y", "-v", "error", "-i", str(film_audio), "-i", str(closing), "-filter_complex", graph, "-map", "[out]", "-c:a", "aac", "-b:a", "192k", str(out)],
                   check=True, capture_output=True)
    return length + gap + _closing_seconds(closing), length + gap


def _closing_seconds(path: Path) -> float:
    return A.probe_duration(path)


def closing_voice(language: str) -> tuple[Path, str]:
    """The narrator's closing line spoken (the file and the text); a text spoken before is reused."""
    text = closing_text(language)
    return V.run_sync(CtaVoice().render_async(language, text)).wav, text


def closing_cues(text: str, start: float, end: float, max_chars: int = 30) -> list[dict]:
    """The closing line as subtitle cues over the time it is spoken (each cue's share of the time follows its characters)."""
    lines: list[str] = []
    current: list[str] = []
    for word in text.split():
        if current and len(" ".join([*current, word])) > max_chars:
            lines.append(" ".join(current))
            current = []
        current.append(word)
    lines.append(" ".join(current))
    total, at, out = sum(len(x) for x in lines), start, []
    for line in lines:
        span = (end - start) * len(line) / total
        out.append({"start": round(at, 3), "end": round(at + span, 3), "text": line})
        at += span
    return out


def speaker_labels(script: dict, start: float, end: float) -> list[dict]:
    """The film's speaker labels (who is speaking, as the film shows them) inside the cut, on the Short's own clock."""
    return [{"start": round(max(o["start"], start) - start, 3), "end": round(min(o["end"], end) - start, 3), "text": o["text"]}
            for o in script.get("overlays") or [] if o.get("kind") == "speaker" and o["end"] > start and o["start"] < end and min(o["end"], end) - max(o["start"], start) > 0.3]
