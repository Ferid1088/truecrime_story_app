"""The video of a short clip, 1080x1920: what is on screen when, and the ffmpeg command that makes it.

Timeline (seconds): the hook (the avatar, from the first frame), the context and the detail (the film's pictures, each a few seconds, slowly zoomed), the reaction
and the invitation (the avatar again). The voices follow one another with a short gap; the music bed starts when the hook ends and lies under the voice; the words
are burned in from the first word, a few at a time. The avatar's picture is the film's own look, cropped to the vertical frame around the host's face."""

from __future__ import annotations

import math
import re
import unicodedata
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw

from app.core.ai_config import ClipVideoConfig, ai_config
from app.core.media_tools import ffmpeg_bin
from app.documentary.visuals import typography as TY

ORDER = ("hook", "context", "detail", "reaction", "cta")
TURKISH_UPPER = str.maketrans({"i": "İ", "ı": "I"})
RTL = ("ar",)


def display_title(text: str, language: str) -> str:
    """The title as the clip shows it: capitals in the Latin scripts (Turkish with its dotted İ), as written in Arabic."""
    if language in RTL:
        return text.strip()
    return text.strip().translate(TURKISH_UPPER).upper() if language == "tr" else text.strip().upper()


class ClipVideoError(RuntimeError):
    pass


@dataclass(frozen=True)
class Plan:
    starts: dict[str, float]
    seconds: dict[str, float]
    segments: list[dict]
    total: float
    music_start: float
    music_end: float


def plan_timeline(seconds: dict[str, float], cfg: ClipVideoConfig | None = None) -> Plan:
    """The start of every voice and the three picture segments: the avatar (hook), the film's pictures (context and detail), the avatar (reaction and invitation)."""
    cfg = cfg or ai_config.short_clips_settings().video
    starts, t = {}, 0.0
    for part in ORDER:
        starts[part] = round(t, 3)
        t += seconds[part] + (cfg.gap_seconds if seconds[part] else 0.0)           # a part with no voice takes no time
    total = round(starts["cta"] + seconds["cta"] + cfg.tail_seconds, 3)
    segments = [{"kind": "avatar", "part": "hook", "start": 0.0, "end": starts["context"]},
                {"kind": "pictures", "start": starts["context"], "end": starts["reaction"]},
                {"kind": "avatar", "part": "reaction", "start": starts["reaction"], "end": total}]
    return Plan(starts, dict(seconds), segments, total, 0.0, segments[2]["start"])        # the music plays from the first second until the second avatar part begins; that part has none


def picture_count(seconds: float, cfg: ClipVideoConfig | None = None) -> int:
    """How many pictures fill the middle: each stays between the configured minimum and maximum seconds."""
    cfg = cfg or ai_config.short_clips_settings().video
    low, high = cfg.picture_seconds
    best = max(1, round(seconds / ((low + high) / 2)))
    return max(1, min(best, cfg.pictures_max, math.floor(seconds / low) or 1))


PUNCTUATION_AT_THE_ENDS = re.compile(r"^[\W_]+|[\W_]+$")


def caption_word(word: str) -> str:
    """A spoken word as the caption shows it: no punctuation at its ends (a comma, a full stop, a quotation mark, «», the Arabic comma and question mark); what is inside the word (a hyphen, an
    apostrophe, a half-space) stays. A «word» that is only punctuation becomes empty."""
    return PUNCTUATION_AT_THE_ENDS.sub("", unicodedata.normalize("NFC", word))


def chunks(voices: dict[str, dict], plan: Plan, cfg: ClipVideoConfig | None = None) -> list[dict]:
    """The captions: one word each, in the order of the film, shown from the time the voice starts to say it until it has said it (`hold_seconds` later at most, and never over the next word),
    so that the word goes away and the next one comes. The times are those of the words of every part, moved to its start."""
    cfg = cfg or ai_config.short_clips_settings().video
    out = []
    for part in (p for p in ORDER if p in voices):                # a part with no words has no voice and no captions
        words = [(shown, w[1], w[2]) for w in voices[part].get("words") or [] if (shown := caption_word(w[0]))]
        for i, (text, start, end) in enumerate(words):
            begin = plan.starts[part] + start
            stop = plan.starts[part] + end + cfg.caption.hold_seconds
            if i + 1 < len(words):
                stop = min(stop, plan.starts[part] + words[i + 1][1])
            out.append({"text": text, "start": round(begin, 3), "end": round(max(stop, begin + 0.05), 3)})
    return out


def caption_image(text: str, language: str, path: Path, cfg: ClipVideoConfig | None = None) -> tuple[int, int]:
    """One caption as a transparent picture the width of the frame (white words with a dark outline); returns its size."""
    cfg = cfg or ai_config.short_clips_settings().video
    c = cfg.caption
    size = round(c.size * cfg.height)
    font = TY.font(language, "sans", "bold", size)
    shown, width = display_title(text, language), c.max_width
    lines = TY.wrap(shown, font, language, round(width * cfg.width))
    while len(lines) > 1 and len(lines[-1].split()) == 1 and width > 0.5:      # a lone word on the last line: narrower lines balance it
        width -= 0.06
        lines = TY.wrap(shown, font, language, round(width * cfg.width))
    line_h = round(size * 1.25)
    height = line_h * len(lines) + size
    image = Image.new("RGBA", (cfg.width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    stroke = max(1, round(size * c.stroke_fraction))
    for i, line in enumerate(lines):
        TY.draw_text(draw, (cfg.width / 2, size / 2 + i * line_h), line, font, language, fill=c.ink, anchor="ma", stroke_width=stroke, stroke_fill=c.stroke)
    image.save(path)
    return image.size


def avatar_crop(frame_size: tuple[int, int], face_center_x: float, cfg: ClipVideoConfig | None = None) -> tuple[int, int]:
    """(width, left) of the vertical window cut out of the avatar's landscape frame: the full height, centred on the host's face and kept inside the frame."""
    cfg = cfg or ai_config.short_clips_settings().video
    width = round(frame_size[1] * cfg.width / cfg.height * cfg.avatar_crop_width_fraction)
    width -= width % 2
    left = min(max(round(face_center_x - width / 2), 0), frame_size[0] - width)
    return width, left - left % 2


def loudness_filter(cfg: ClipVideoConfig) -> str:
    """The last step of the sound: loudness normalised to the target, back at 48 kHz stereo, and a limiter at the true-peak ceiling (the AAC encode overshoots a limit set at full scale)."""
    d = cfg.delivery
    return f"loudnorm=I={d.lufs}:TP={d.true_peak}:LRA={d.lra},aformat=sample_rates=48000:channel_layouts=stereo,alimiter=limit={10 ** (d.true_peak / 20):.3f}:level=disabled"


def encode_args(cfg: ClipVideoConfig) -> list[str]:
    """How the file is encoded for the platforms: H.264 4:2:0 at a fixed frame rate with a closed GOP (a key frame every `gop_seconds`, none added at scene cuts) and AAC-LC stereo at 48 kHz, with the index at the front and no edit list (Instagram refuses a file with one)."""
    d = cfg.delivery
    gop = round(d.gop_seconds * cfg.fps)
    return ["-c:v", "libx264", "-preset", cfg.preset, "-crf", str(cfg.crf), "-maxrate", d.maxrate, "-bufsize", d.bufsize, "-g", str(gop), "-keyint_min", str(gop), "-sc_threshold", "0",
            "-x264-params", "open-gop=0", "-pix_fmt", "yuv420p", "-r", str(cfg.fps), "-fps_mode", "cfr", "-c:a", "aac", "-b:a", d.audio_bitrate, "-ar", "48000", "-ac", "2", "-movflags", "+faststart+negative_cts_offsets", "-use_editlist", "0"]


def delivery_command(source: Path, out: Path, cfg: ClipVideoConfig | None = None, cover: Path | None = None) -> list[str]:
    """The ffmpeg command that makes a delivery copy of a finished clip (the original is only read): the same picture and words, encoded as the platforms ask and with their sound level.
    With a `cover` image the copy opens with it for `delivery.cover_lead_seconds` (silent), because Facebook takes the first frame of a Reel as its thumbnail."""
    cfg = cfg or ai_config.short_clips_settings().video
    ff = ffmpeg_bin() or "ffmpeg"
    lead = cfg.delivery.cover_lead_seconds
    if cover is None or lead <= 0:
        return [ff, "-y", "-v", "error", "-i", str(source), "-map", "0:v:0", "-map", "0:a:0", "-af", loudness_filter(cfg), *encode_args(cfg), str(out)]
    W, H, fps = cfg.width, cfg.height, cfg.fps
    graph = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},scale=out_range=tv,setsar=1,fps={fps},format=yuv420p,trim=0:{lead:.3f},setpts=PTS-STARTPTS[c];"
             f"[1:v]scale={W}:{H}:flags=lanczos,setsar=1,fps={fps},format=yuv420p[v];[c][v]concat=n=2:v=1:a=0[video];"
             f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo,adelay={round(lead * 1000)}:all=1,{loudness_filter(cfg)}[audio]")
    return [ff, "-y", "-v", "error", "-loop", "1", "-framerate", str(fps), "-t", f"{lead:.3f}", "-i", str(cover), "-i", str(source), "-filter_complex", graph, "-map", "[video]", "-map", "[audio]", *encode_args(cfg), str(out)]


def assemble_command(plan: Plan, *, voices: dict[str, Path], avatars: dict[str, Path], crops: dict[str, tuple[int, int]], pictures: list[Path], captions: list[tuple[Path, dict]],
                     music: Path | None, out: Path, cfg: ClipVideoConfig | None = None) -> list[str]:
    """The ffmpeg command: segments of video one after the other, the captions over them, the voices at their starts, the music bed ducked under the voice."""
    cfg = cfg or ai_config.short_clips_settings().video
    ff = ffmpeg_bin()
    if not ff:
        raise ClipVideoError("ffmpeg is not available")
    W, H, fps = cfg.width, cfg.height, cfg.fps
    cmd, graph, labels, n = [ff, "-y", "-v", "error"], [], [], 0
    mid = plan.segments[1]
    each = (mid["end"] - mid["start"]) / len(pictures)
    for seg in plan.segments:
        length = seg["end"] - seg["start"]
        if seg["kind"] == "avatar":
            crop_w, left = crops[seg["part"]]
            cmd += ["-i", str(avatars[seg["part"]])]
            graph.append(f"[{n}:v]crop={crop_w}:ih:{left}:0,scale={W}:{H}:flags=lanczos,fps={fps},tpad=stop_mode=clone:stop_duration={length:.3f},trim=0:{length:.3f},setpts=PTS-STARTPTS,setsar=1[s{n}]")
            labels.append(f"[s{n}]")
            n += 1
        else:
            for k, picture in enumerate(pictures):
                frames = max(2, round(each * fps))
                zoom = f"min(zoom+{cfg.picture_zoom / frames:.6f},{1 + cfg.picture_zoom:.4f})" if k % 2 == 0 else f"if(eq(on,0),{1 + cfg.picture_zoom:.4f},max(zoom-{cfg.picture_zoom / frames:.6f},1.0))"
                cmd += ["-loop", "1", "-framerate", str(fps), "-t", f"{each:.3f}", "-i", str(picture)]
                graph.append(f"[{n}:v]split=2[bg{n}][fg{n}];[bg{n}]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=28:4,eq=brightness=-0.12[b{n}];"
                             f"[fg{n}]scale={W}:-2[f{n}];[b{n}][f{n}]overlay=(W-w)/2:(H-h)/2,zoompan=z='{zoom}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={fps},"
                             f"trim=0:{each:.3f},setpts=PTS-STARTPTS,setsar=1[s{n}]")
                labels.append(f"[s{n}]")
                n += 1
    graph.append("".join(labels) + f"concat=n={len(labels)}:v=1:a=0[base]")
    last, y = "base", round(cfg.caption.center_y * H)
    for k, (image, chunk) in enumerate(captions):
        cmd += ["-loop", "1", "-framerate", str(fps), "-t", f"{plan.total:.3f}", "-i", str(image)]
        top = y - Image.open(image).height // 2
        graph.append(f"[{last}][{n}:v]overlay=0:{top}:enable='between(t,{chunk['start']:.3f},{chunk['end']:.3f})'[c{k}]")
        last, n = f"c{k}", n + 1
    voice_labels = []
    for part in (p for p in ORDER if p in voices):               # only the parts that have a voice
        cmd += ["-i", str(voices[part])]
        graph.append(f"[{n}:a]aformat=sample_rates=48000:channel_layouts=stereo,adelay={round(plan.starts[part] * 1000)}:all=1[v{n}]")
        voice_labels.append(f"[v{n}]")
        n += 1
    graph.append("".join(voice_labels) + f"amix=inputs={len(voice_labels)}:normalize=0:duration=longest,apad=whole_dur={plan.total:.3f}[voice]")
    if music is not None:
        m = cfg.music
        length = plan.music_end - plan.music_start
        fade_out = min(m.fade_out, length / 2)
        ratio = round(1.0 / max(1.0 - m.duck, 0.05), 2)
        cmd += ["-i", str(music)]
        graph += [f"[{n}:a]aformat=sample_rates=48000:channel_layouts=stereo,atrim=0:{length:.3f},asetpts=PTS-STARTPTS,afade=t=in:st=0:d={m.fade_in},afade=t=out:st={length - fade_out:.3f}:d={fade_out:.3f},"
                  f"adelay={round(plan.music_start * 1000)}:all=1,apad=whole_dur={plan.total:.3f},volume={m.volume}[m]",
                  "[voice]asplit=2[va][vb]", f"[m][va]sidechaincompress=threshold=0.02:ratio={ratio}:attack=20:release=400[md]", f"[vb][md]amix=inputs=2:normalize=0:duration=longest,{loudness_filter(cfg)}[a]"]
    else:
        graph.append(f"[voice]{loudness_filter(cfg)}[a]")
    return cmd + ["-filter_complex", ";".join(graph), "-map", f"[{last}]", "-map", "[a]", "-t", f"{plan.total:.3f}", *encode_args(cfg), str(out)]


def assemble(command: list[str]) -> None:
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise ClipVideoError(f"ffmpeg could not make the clip video: {result.stderr[-400:]}")
