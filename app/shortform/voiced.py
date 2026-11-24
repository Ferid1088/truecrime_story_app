"""The voice of a Short: the narrator tells the hook, a few words about the stretch of the film that is shown, and the invitation to the full story (together 10 to 12 seconds). The three
parts are voiced one by one in the language's voice (the speed and settings of the short clips), laid on a timeline with short pauses, mixed over a music bed and cut into subtitle cues from
the real times of the words."""

from __future__ import annotations

import hashlib
import subprocess
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.core.media_tools import ffmpeg_bin
from app.documentary import opening_block as OB
from app.documentary import opening_media as OM
from app.documentary import storage
from app.shortform import clip_music as CMU
from app.shortform.clip_video import caption_word

PARTS = ("hook", "body", "cta")


class ShortLengthError(RuntimeError):
    """The voiced Short is outside the length it must have; the writer is asked again with the measured seconds."""

    def __init__(self, seconds: float, low: float, high: float):
        super().__init__(f"the voiced short is {seconds:.1f} s, it must be {low:g} to {high:g} s")
        self.seconds, self.low, self.high = seconds, low, high


@dataclass(frozen=True)
class Voiced:
    voices: dict[str, dict]
    starts: dict[str, float]
    seconds: float
    cues: list[dict]
    audio: Path


def invitation(language: str) -> str:
    return ai_config.short_form.voiced.invitation[language]


def _seconds(text: str, language: str) -> float:
    """The estimated time the narrator needs for a text: the words at the language's speaking rate, divided by the local speed the voice is made faster at."""
    return round(len(str(text or "").split()) / (_wpm(language) / 60), 1) / OB.post_speed_for(language)


def _wpm(language: str) -> float:
    """The speaking rate of the Short's voice: the measured rate of the language where one is set, else the narrator's rate."""
    own, host = ai_config.short_form.voiced.words_per_minute, ai_config.host.words_per_minute
    return own.get(language) or host.get(language, host["en"])


def word_budget(language: str) -> tuple[int, int]:
    """The words the hook and the body together may have so that the Short (hook, body, invitation, two pauses, the tail) is about its target length: from the language's speaking rate."""
    cfg, prod = ai_config.short_form.voiced, ai_config.short_form.production
    left = prod.target_seconds - cfg.tail_seconds - 2 * cfg.gap_seconds - _seconds(invitation(language), language)
    per_second = _wpm(language) / 60
    return max(4, round(left * per_second * OB.post_speed_for(language) * 0.92)), max(5, round(left * per_second * OB.post_speed_for(language) * 1.04))


def estimate_seconds(hook: str, body: str, language: str) -> float:
    """The length of the Short from the words alone (no speech made yet)."""
    cfg = ai_config.short_form.voiced
    spoken = sum(_seconds(t, language) for t in (hook, body, invitation(language)))
    return round(spoken + 2 * cfg.gap_seconds + cfg.tail_seconds, 1)


def folder(case_id: int, language: str) -> Path:
    d = storage.case_dir(case_id) / "short_voices" / language
    d.mkdir(parents=True, exist_ok=True)
    return d


async def speak(db: Session, case_id: int, language: str, key: str, texts: dict[str, str], renderer=None) -> dict[str, dict]:
    """The voice of the hook, the body and the invitation (a part voiced before from the same text, voice and settings is reused, not paid for again)."""
    return {part: await OM.voice_part(db, case_id, language, part, texts[part], renderer, folder=folder(case_id, language), block_id=f"short_{key}_{part}", tempo=OB.post_speed_for(language))
            for part in PARTS}


def timeline(voices: dict[str, dict]) -> tuple[dict[str, float], float]:
    """Where each part starts (seconds from the start of the Short) and the Short's length: the parts with the pauses between them, then the tail."""
    cfg = ai_config.short_form.voiced
    starts, at = {}, 0.0
    for part in PARTS:
        starts[part] = round(at, 3)
        at += voices[part]["seconds"] + cfg.gap_seconds
    return starts, round(at - cfg.gap_seconds + cfg.tail_seconds, 3)


def cues_of(voices: dict[str, dict], starts: dict[str, float]) -> list[dict]:
    """The subtitles: the spoken words in groups of at most `caption_words` words and `caption_chars` characters, each shown from the time its first word is said until its last has been said."""
    cfg = ai_config.short_form.voiced
    cues = []
    for part in PARTS:
        group: list[list] = []
        words = [w for w in voices[part].get("words") or [] if caption_word(w[0])]

        def close():
            if group:
                cues.append({"start": round(starts[part] + group[0][1], 3), "end": round(starts[part] + group[-1][2], 3), "text": " ".join(w[0] for w in group)})
                group.clear()

        for w in words:
            if group and (len(group) >= cfg.caption_words or len(" ".join([x[0] for x in group] + [w[0]])) > cfg.caption_chars):
                close()
            group.append(w)
        close()
    return cues


def music_for(db: Session, case_id: int, key: str) -> dict:
    """The bed under a Short: one of the active beds of the short-clip library, the same one for the same idea in every language; none to take is an error (no silent Short)."""
    tracks = CMU.ClipMusic(db).active()
    if not tracks:
        raise RuntimeError("the short-clip music library has no bed to put under a Short")
    track = tracks[int(hashlib.sha256(f"{case_id}:{key}".encode()).hexdigest(), 16) % len(tracks)]
    return {"track_id": track.id, "code": track.track_code, "path": storage.resolve(track.file_path), "seconds": track.seconds}


def mix(voices: dict[str, dict], starts: dict[str, float], seconds: float, music: Path, out: Path) -> Path:
    """The audio of the Short: the three voices at their starts over the music bed, which is quiet, fades in and out and ends with the Short."""
    cfg = ai_config.short_form.voiced
    command = [ffmpeg_bin() or "ffmpeg", "-y", "-v", "error"]
    for part in PARTS:
        command += ["-i", str(storage.resolve(voices[part]["path"]))]
    command += ["-stream_loop", "-1", "-i", str(music)]
    fade = cfg.music_fade_seconds
    graph = [f"[{i}:a]aformat=sample_rates=44100:channel_layouts=stereo,adelay={round(starts[part] * 1000)}|{round(starts[part] * 1000)}[v{i}]" for i, part in enumerate(PARTS)]
    graph.append(f"[3:a]aformat=sample_rates=44100:channel_layouts=stereo,atrim=0:{seconds},volume={cfg.music_volume},afade=t=in:d={fade},afade=t=out:st={max(seconds - fade, 0):.3f}:d={fade}[m]")
    graph.append(f"[v0][v1][v2][m]amix=inputs=4:normalize=0:duration=longest,atrim=0:{seconds}[o]")
    subprocess.run(command + ["-filter_complex", ";".join(graph), "-map", "[o]", "-c:a", "aac", "-b:a", "192k", str(out)], check=True, capture_output=True)
    return out


def checked_length(seconds: float) -> None:
    prod = ai_config.short_form.production
    if not prod.min_seconds <= seconds <= prod.max_seconds:
        raise ShortLengthError(seconds, prod.min_seconds, prod.max_seconds)
