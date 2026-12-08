"""The vertical Short of a plan: the documentary's own audio cut at turn boundaries (music and sound design stay as mixed), the spoken invitation, on-screen identification of the speaker, the
disclosure and burned-in words, encoded with the Shorts' delivery arguments (`clip_video.encode_args`, `loudness_filter`). The picture is the film's visual span when the timeline has one; without it a
plain background stands in (a placeholder, said so in the plan). Word times of a take are not stored, so the burned words are spread over their turn by length: an estimate."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from app.core.ai_config import ai_config
from app.core.media_tools import ffmpeg_bin, ffprobe_bin
from app.shortform import clip_video as CV
from app.shortform.character.plan import ShortPlan
from app.shortform.character.settings import CharacterShortsConfig, settings
from app.shortform.character.timeline import SpeakerTimeline


def bounds(plan: ShortPlan, timeline: SpeakerTimeline, cfg: CharacterShortsConfig | None = None) -> tuple[float, float]:
    """Where the audio is cut: a little before the first turn and after the last, never further than half the silence to the neighbouring turn (no word of another speaker is heard)."""
    cfg = cfg or settings()
    s = cfg.seconds
    turns = timeline.turns
    first, last = timeline.turn(plan.turn_ids[0]), timeline.turn(plan.turn_ids[-1])
    i, j = turns.index(first), turns.index(last)
    start = first.start - (min(s.lead, (first.start - turns[i - 1].end) / 2) if i > 0 else s.lead)
    end = last.end + (min(s.tail, (turns[j + 1].start - last.end) / 2) if j + 1 < len(turns) else s.tail)
    return max(0.0, start), end


def _run(command: list[str]) -> None:
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise CV.ClipVideoError(f"ffmpeg failed: {result.stderr[-400:]}")


def audio(plan: ShortPlan, timeline: SpeakerTimeline, invitation: Path, out: Path, cfg: CharacterShortsConfig | None = None) -> tuple[float, float]:
    """The Short's sound: the cut of the mix with a short fade at both ends, a pause, then the spoken invitation. Returns (the length in seconds, the second where the invitation starts)."""
    cfg = cfg or settings()
    start, end = bounds(plan, timeline, cfg)
    fade, gap = cfg.seconds.fade, cfg.seconds.cta_gap
    ff = ffmpeg_bin() or "ffmpeg"
    graph = (f"[0:a]atrim={start:.3f}:{end:.3f},asetpts=PTS-STARTPTS,afade=t=in:d={fade},afade=t=out:st={end - start - fade:.3f}:d={fade},aformat=sample_rates=48000:channel_layouts=stereo[a];"
             f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo,adelay={round(gap * 1000)}:all=1[b];[a][b]concat=n=2:v=0:a=1[out]")
    _run([ff, "-y", "-v", "error", "-i", timeline.mix, "-i", str(invitation), "-filter_complex", graph, "-map", "[out]", str(out)])
    return end - start + gap + _seconds(invitation), end - start + gap


def _seconds(path: Path) -> float:
    result = subprocess.run([ffprobe_bin() or "ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return float(result.stdout.strip())


def events(plan: ShortPlan, timeline: SpeakerTimeline, total: float, cta_start: float, cfg: CharacterShortsConfig | None = None) -> list[tuple[str, float, float, float]]:
    """(text, from, to, row) of everything burned in, on the Short's own clock: the speaker label (row 0), the words of each turn in chunks (row 1), the disclosure and the invitation (row 2)."""
    cfg = cfg or settings()
    origin = bounds(plan, timeline, cfg)[0]
    out = []
    for turn_id in plan.turn_ids:
        turn = timeline.turn(turn_id)
        a, b = turn.start - origin, turn.end - origin
        source = plan.source_labels[turn_id]
        out.append((f"{plan.labels[turn_id]}" + (f" · {source}" if source else ""), a, b, 0))
        words = turn.text.split()
        size = cfg.video.caption_words
        chunks = [words[i:i + size] for i in range(0, len(words), size)]
        total_chars = sum(len(" ".join(c)) for c in chunks)
        t = a + 0.1
        for chunk in chunks:
            length = (b - a - 0.2) * len(" ".join(chunk)) / total_chars
            out.append((" ".join(chunk), t, t + length, 1))
            t += length
    out.append((plan.disclosure, 0.0, cfg.video.disclosure_seconds, 2))
    out.append((plan.cta, cta_start, total, 1))
    return out


def video(plan: ShortPlan, timeline: SpeakerTimeline, sound: Path, total: float, cta_start: float, out: Path, cfg: CharacterShortsConfig | None = None) -> None:
    cfg = cfg or settings()
    v = ai_config.short_clips_settings().video
    ff = ffmpeg_bin() or "ffmpeg"
    small = v.model_copy(update={"caption": v.caption.model_copy(update={"size": v.caption.size * cfg.video.label_scale})})
    rows = {0: round(cfg.video.label_center_y * v.height), 1: round(v.caption.center_y * v.height), 2: round(0.88 * v.height)}
    with tempfile.TemporaryDirectory() as tmp:
        command = [ff, "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c={cfg.video.background}:s={v.width}x{v.height}:r={v.fps}:d={total:.3f}"]
        graph, last, n = [], "0:v", 1
        for k, (text, a, b, row) in enumerate(events(plan, timeline, total, cta_start, cfg)):
            image = Path(tmp) / f"c{k}.png"
            _, height = CV.caption_image(text, plan.language, image, v if row == 1 else small)
            command += ["-loop", "1", "-framerate", str(v.fps), "-t", f"{total:.3f}", "-i", str(image)]
            graph.append(f"[{last}][{n}:v]overlay=0:{rows[row] - height // 2}:enable='between(t,{a:.3f},{b:.3f})'[c{k}]")
            last, n = f"c{k}", n + 1
        command += ["-i", str(sound)]
        graph.append(f"[{n}:a]{CV.loudness_filter(v)}[a]")
        _run(command + ["-filter_complex", ";".join(graph), "-map", f"[{last}]", "-map", "[a]", "-t", f"{total:.3f}", *CV.encode_args(v), str(out)])
