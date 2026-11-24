"""The end of the film: after the avatar's last word the film goes on for `after_seconds`, with a deep, reflective music that begins quietly
`lead_seconds` before the avatar finishes (so it never covers the voice), grows once the voice is done and fades out at the very end, and
the channel's logo fading in slowly on the dark ground. The music is a track of the music library (a loopable, unresolved interlude): nothing is
generated, nothing is paid. The film's audio gets a new file with the music mixed in; the script gets an `outro` shot and the new length."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import subprocess
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.ai_config import ai_config
from app.core.media_tools import ffmpeg_bin, ffprobe_bin
from app.db.models import MusicTrack
from app.documentary import storage

FLOOR_DB = -60.0
log = logging.getLogger(__name__)


class OutroError(RuntimeError):
    pass


def stages(lead: float, total: float) -> list[tuple[float, float, float, float]]:
    """The music's level in dB, as straight lines in dB over the music's own time: (from second, to second, from dB, to dB)."""
    cfg = ai_config.outro_settings()
    rise_end = min(lead + cfg.rise_seconds, total)
    fade_start = max(total - cfg.fade_out_seconds, rise_end)
    return [(0.0, lead, cfg.start_db, cfg.speech_db), (lead, rise_end, cfg.speech_db, cfg.full_db),
            (rise_end, fade_start, cfg.full_db, cfg.full_db), (fade_start, total, cfg.full_db, FLOOR_DB)]


def gain_db(t: float, lead: float, total: float) -> float:
    """The music's level at second `t` of the music (the same line the mix uses)."""
    for a, b, da, db in stages(lead, total):
        if b - a > 1e-9 and t < b:
            return da + (db - da) * min(max((t - a) / (b - a), 0.0), 1.0)
    return FLOOR_DB


def expression(lead: float, total: float) -> str:
    """The same envelope as an ffmpeg `volume` expression of the time `t` (linear in dB, so the rise is smooth to the ear)."""
    parts = []
    for a, b, da, db in stages(lead, total):
        if b - a < 1e-9:
            continue
        parts.append((b, f"pow(10,({da:.3f}+({db - da:.3f})*(t-{a:.3f})/{b - a:.3f})/20)"))
    expr = f"pow(10,{FLOOR_DB}/20)"
    for b, e in reversed(parts):
        expr = f"if(lt(t,{b:.3f}),{e},{expr})"
    return expr


def library_fallback(db: Session) -> Path:
    """A loopable track of the library of the configured fallback kind and mood: the first variant whose file exists."""
    cfg = ai_config.outro_settings().music
    for track in db.query(MusicTrack).filter_by(kind=cfg.fallback_kind, mood=cfg.fallback_mood).order_by(MusicTrack.variant).all():
        path = storage.resolve(track.file_path)
        if path is not None and path.exists():
            return path
    raise OutroError(f"the closing music could not be made and the library has no {cfg.fallback_kind} track of the mood "
                     f"{cfg.fallback_mood!r} to use instead")


async def track_path(db: Session, case_id: int | None = None) -> tuple[Path, str]:
    """The closing music and a note on where it came from. The track made for the ending is generated through the music library the first
    time a film needs it (a few cents, booked to the case) and kept: every language and film uses the same file. It is inactive in the
    library, so the director never chooses it for another scene. When it cannot be made the library's fallback track is used, and the
    note says so."""
    from app.documentary.music import MusicLibrary

    cfg = ai_config.outro_settings().music
    track = db.query(MusicTrack).filter_by(track_code=cfg.track_code).first()
    library = MusicLibrary()
    if track is None:
        track = MusicTrack(track_code=cfg.track_code, kind=cfg.fallback_kind, mood=cfg.fallback_mood,
                           variant=library._next_variant(db, cfg.fallback_kind, cfg.fallback_mood), seconds=cfg.seconds, loop=True,
                           prompt=cfg.prompt, situation="The closing music of a film: deep and reflective, from the avatar's last words to the end",
                           tags_json=json.dumps(["outro", "closing", "reflective"]), provider=library.cfg.provider, active=False)
        db.add(track)
        db.commit()
    try:
        path, paid = await library.ensure_track(db, track)
    except Exception as e:  # noqa: BLE001 - a provider or normalisation failure must not stop the film's ending
        log.warning("the closing music could not be made: %s", e)
        return library_fallback(db), f"the library's {ai_config.outro_settings().music.fallback_kind} track (the closing music could not be made: {type(e).__name__})"
    if paid is not None and case_id is not None:
        try:
            from app.documentary.music_cost import book_track

            book_track(db, track, int(case_id))
        except Exception as e:  # noqa: BLE001 - booking never breaks the film
            log.warning("music cost booking failed for %s: %s", track.track_code, e)
    return path, f"{track.track_code}" + (" (made now)" if paid is not None else "")


def audio_format(path: Path) -> tuple[int, str]:
    """(sample rate, channel layout name) of an audio file: the film's voice keeps exactly its own format."""
    probe = subprocess.run([ffprobe_bin(), "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=sample_rate,channels",
                            "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    rate, channels = (probe.stdout.strip().split(",") + ["44100", "2"])[:2]
    return int(rate), "mono" if int(channels) == 1 else "stereo"


CROSSFADE_SECONDS = 2.0


def audio_seconds(path: Path) -> float:
    probe = subprocess.run([ffprobe_bin(), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True)
    return float(probe.stdout.strip() or 0.0)


def repeats_needed(track_seconds: float, total: float) -> tuple[int, float]:
    """How many copies of the track, one crossfaded into the next, make `total` seconds, and the crossfade's length."""
    fade = min(CROSSFADE_SECONDS, track_seconds / 4)
    n = 1
    while track_seconds * n - fade * (n - 1) < total:
        n += 1
    return n, fade


def mix_command(base: Path, music: Path, out: Path, speech_end: float, new_duration: float,
                voice: tuple[Path, float] | None = None) -> list[str]:
    """ffmpeg: the film's audio padded to its new length (its own sample rate and channels, untouched), the music looped, brought to that
    format, shaped by the envelope and laid in at `speech_end - lead`; `voice` (file, start second) is the spoken goodbye laid over the pad
    at its start. `speech_end` is where the last voice ends (the goodbye when there is one)."""
    cfg = ai_config.outro_settings()
    rate, layout = audio_format(base)
    start = max(speech_end - cfg.lead_seconds, 0.0)
    total = new_duration - start
    lead = speech_end - start
    delay = round(start * 1000)
    copies, fade = repeats_needed(audio_seconds(music), total)
    joined = "[1:a]"
    chain = []
    for n in range(2, copies + 1):                                   # the track repeats, each copy crossfaded into the one before
        chain.append(f"{joined}[{n}:a]acrossfade=d={fade:.3f}:c1=tri:c2=tri[c{n}]")
        joined = f"[c{n}]"
    graph = (f"[0:a]apad=whole_dur={new_duration:.3f}[b];" + "".join(c + ";" for c in chain) +
             f"{joined}aformat=channel_layouts={layout},aresample={rate},atrim=0:{total:.3f},asetpts=PTS-STARTPTS,"
             f"volume='{expression(lead, total)}':eval=frame,adelay={delay}|{delay}[m];")
    inputs = [item for _ in range(copies) for item in ("-i", str(music))]
    if voice is None:
        graph += f"[b][m]amix=inputs=2:normalize=0:duration=first:dropout_transition=0,atrim=0:{new_duration:.3f}[a]"
    else:
        said, said_at = voice
        said_delay = round(said_at * 1000)
        graph += (f"[{copies + 1}:a]aformat=channel_layouts={layout},aresample={rate},adelay={said_delay}|{said_delay}[v];"
                  f"[b][m][v]amix=inputs=3:normalize=0:duration=first:dropout_transition=0,atrim=0:{new_duration:.3f}[a]")
        inputs += ["-i", str(said)]
    return [ffmpeg_bin(), "-y", "-v", "error", "-i", str(base), *inputs, "-filter_complex", graph, "-map", "[a]", "-c:a", "pcm_s16le", str(out)]


def integrated_lufs(path: Path) -> float:
    """The integrated loudness of an audio file (EBU R128)."""
    run = subprocess.run([ffmpeg_bin(), "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128=framelog=quiet", "-f", "null", "-"],
                         capture_output=True, text=True)
    found = re.findall(r"I:\s+(-?\d+(?:\.\d+)?) LUFS", run.stderr)
    if not found:
        raise OutroError(f"the loudness of {path.name} could not be measured: {run.stderr[-200:]}")
    return float(found[-1])


async def signoff_voice(db: Session, case_id: int, language: str, narration: Path) -> tuple[Path, float, str]:
    """The owner's goodbye line in the narrator's voice of the language, in the narration's default style, at the loudness of the film's own narration.
    Made once per text, voice and settings and kept next to the film's audio; a language without a text or a voice is an error, never silence."""
    from app.documentary import host_scenes as HS
    from app.documentary.voice_render import VoiceRenderer

    texts = ai_config.outro_settings().signoff.texts
    text = texts.get(language)
    vcfg = ai_config.voice.languages.get(language)
    if not text or vcfg is None:
        raise OutroError(f"the goodbye line cannot be voiced: {language!r} has no text in outro.signoff.texts or no voice in the voice config")
    settings = ai_config.voice.settings_for(ai_config.voice.default_style, language)
    tempo = ai_config.voice.post_speed.get(language, 1.0)
    key = hashlib.sha256(json.dumps([text, vcfg.voice_id, vcfg.model_id, settings, tempo, round(integrated_lufs(narration), 1)],
                                    ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
    folder = storage.production_dir(case_id, language)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"signoff_{key}.wav"
    if not path.exists():
        renderer = VoiceRenderer(db=db, budget_case_id=case_id, budget_stage=f"tts:signoff:{language}", use_asr=False)
        block = {"block_id": f"signoff_{language}", "text": text, "beats": [], "sentences": [{"speech": text, "display": text, "tts": text, "level": None}]}
        result = await renderer.speak_block(block, language, vcfg, settings, ai_config.voice.seed, folder / "signoff_takes")
        take = result["take"]
        audio, _ = HS.sped_up(Path(take["raw_path"]).read_bytes(), tempo, take["alignment"])
        raw = folder / f"signoff_{key}.mp3"
        raw.write_bytes(audio)
        run = subprocess.run([ffmpeg_bin(), "-y", "-v", "error", "-i", str(raw), "-af", f"loudnorm=I={integrated_lufs(narration):.1f}:TP=-1.5:LRA=7",
                              "-ar", str(audio_format(narration)[0]), "-c:a", "pcm_s16le", str(path)], capture_output=True, text=True)
        raw.unlink()
        if run.returncode != 0:
            raise OutroError(f"ffmpeg could not level the goodbye line: {run.stderr[-300:]}")
    return path, audio_seconds(path), text


def speech_end_of(script: dict) -> float:
    """Where the avatar's last word ends (the outro host scene), else the end of the film's story."""
    host = [h for h in script.get("host") or [] if h.get("position") == "final"]
    return float(host[-1]["end"]) if host else float(script["duration"])


async def apply(db: Session, script: dict, case_id: int, language: str, version_id: int) -> dict:
    """The ending of this film: the narrator's closing, then the narrator's goodbye, and the music rises; the script is `after_seconds`
    longer than the goodbye, ends with an `outro` shot, and its audio carries the music and the goodbye."""
    cfg = ai_config.outro_settings()
    if not cfg.enabled:
        return script
    base = storage.resolve(script["audio"]["path"])
    music, music_note = await track_path(db, case_id)
    story_end = speech_end_of(script)
    voice, speech_end, signoff = None, story_end, None
    if cfg.signoff.enabled:
        said, seconds, text = await signoff_voice(db, case_id, language, base)
        said_at = round(story_end + cfg.signoff.gap_seconds, 3)
        voice, speech_end = (said, said_at), round(said_at + seconds, 3)
        signoff = {"start": said_at, "seconds": round(seconds, 3), "text": text}
    new_duration = round(speech_end + cfg.after_seconds, 3)
    out = storage.production_dir(case_id, language) / f"audio_outro_v{version_id}.wav"
    out.parent.mkdir(parents=True, exist_ok=True)
    run = subprocess.run(mix_command(base, music, out, speech_end, new_duration, voice), capture_output=True, text=True)
    if run.returncode != 0:
        raise OutroError(f"ffmpeg could not mix the music of the ending: {run.stderr[-300:]}")
    start = max(speech_end - cfg.lead_seconds, 0.0)
    script["shots"].append({"kind": "outro", "command": "OUTRO", "beat_id": None, "index": len(script["shots"]),
                            "start": round(story_end, 3), "end": new_duration,
                            "motion": "NONE", "speed": 1.0, "transition_in": "CROSSFADE",
                            "why": "the story is told: the narrator says goodbye, the music goes on and the logo fades in"})
    script["audio"] = {**script["audio"], "path": storage.rel(out), "outro": True}
    script["duration"] = new_duration
    script["music"] = [*(script.get("music") or []), {"role": "outro", "cue_id": None, "mood": "reflective", "start": round(start, 3),
                                                       "duration": round(new_duration - start, 3), "level_db": cfg.full_db,
                                                       "track_code": music_note,
                                                       "why": "deep, reflective music from the narrator's goodbye to the end"}]
    script["outro"] = {"start": round(story_end, 3), "seconds": round(new_duration - story_end, 3), "music_start": round(start, 3),
                       **({"signoff": signoff} if signoff else {})}
    return script
