"""Measurements that stand in for listening (nobody on the machine can hear): of a drama version's dry takes and of how it is placed in space.
    PYTHONPATH=. .venv/bin/python scripts/audiodrama_measure.py --work data/audiodrama/test1 [--asr] [--listener N] [--mix OUT.mp3] [--render OUT.mp3]
Prints one JSON report (also written to WORK/measure.json):
  speed       words per second per line, per role and per delivery (measured from the voice's own word times and the segment timing, not the plan's numbers)
  pauses      the silences between segments inside a line and between the voices of a scene
  space       per line: spectral centroid, level and the reverb tail after the voice, as mixed from the listening point, against the same take with no space; the spread per scene
  loudness    LUFS of every take, the gain the mix gives it, and the integrated loudness of the mix
  matching    the voice matching chain over the cached takes: per scene the spread over its voices (sd) of loudness, pause floor and band levels, before and after
  mix         (--render OUT.mp3) the drama mixed from the cached takes with the current mixer and written to OUT.mp3: master loudness and true peak (of the file and of the float master before the encoder),
              the digital-zero stretches, and the layers (voices, beds as mixed and with no duck, the beds' distance under the voices in LU)
  asr         (--asr) a speech recognizer's transcript of every take, with and without a generic hesitation prompt: which fillers and words it hears (a recognizer drops fillers: a filler it hears is proof,
              a filler it does not hear is no proof of absence)
  listener    (--listener N, NOT a gate) the app's audio-listening model describes the naturalness of N takes; its cost is reported
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import statistics
from collections import defaultdict
from pathlib import Path

import numpy as np

from app.agents.runner import run_agent
from app.audiodrama import media
from app.audiodrama.matching import VoiceMatcher
from app.audiodrama.matching import spread as scene_spread
from app.audiodrama.mixer import Mixer
from app.audiodrama.parser import ScriptParser
from app.audiodrama.performance import count_fillers
from app.audiodrama.production import DramaProduction
from app.audiodrama.space import spectral_centroid
from app.audiodrama.store import load_plan
from app.audiodrama.timeline import TimelineBuilder
from app.core.ai_config import ai_config
from app.db.base import SessionLocal
from app.db.models import StoryVersion
from app.providers.generation import get_generation_provider

HESITATION_PROMPT = "ام... اِ... مم... خب... یعنی... آخه..."
FILLER_TOKENS = {"ام", "اِ", "ا", "اِه", "اه", "مم", "ممم", "خب", "یعنی", "آخه", "ببین", "هان", "اوم", "اوهوم"}


def spread(values: list[float]) -> dict:
    return {"n": len(values), "mean": round(statistics.mean(values), 3), "sd": round(statistics.pstdev(values), 3), "min": round(min(values), 3), "max": round(max(values), 3)} if values else {}


def speed_report(script, takes, cfg) -> dict:
    per_line, per_role, per_delivery = {}, defaultdict(list), defaultdict(list)
    for line in script.lines():
        take = takes[line.id]
        span = take.speech_end - take.speech_start
        rate = len(take.words) / span if span > 0 else 0.0
        per_line[line.id] = {"role": line.speaker, "words": len(take.words), "seconds": round(span, 2), "words_per_s": round(rate, 2)}
        per_role[line.speaker].append(rate)
        meta = takes[line.id].path.replace(".mp3", ".json")
        data = json.loads(Path(meta).read_text(encoding="utf-8"))
        for seg in data.get("segments", []):
            if seg["kind"] == "speech" and seg["end"] > seg["start"]:
                per_delivery[seg["delivery"]].append(seg["words"] / (seg["end"] - seg["start"]))
    return {"per_line": per_line, "per_role": {r: spread(v) for r, v in per_role.items()}, "per_delivery": {d: spread(v) for d, v in per_delivery.items()},
            "all_lines": spread([v["words_per_s"] for v in per_line.values()])}


def pause_report(script, takes, timeline) -> dict:
    inside = []
    for line in script.lines():
        data = json.loads(Path(takes[line.id].path.replace(".mp3", ".json")).read_text(encoding="utf-8"))
        segs = data.get("segments", [])
        inside += [round(b["start"] - a["end"], 2) for a, b in zip(segs, segs[1:], strict=False) if a["kind"] == "speech" and b["kind"] == "speech"]
    between = [round(p.speech_at - p.holder_end, 2) for p in timeline.placements]
    return {"inside_lines_s": spread(inside), "between_voices_s": spread(between), "overlaps": sum(1 for v in between if v < 0), "turns": len(between)}


def space_report(script, timeline, mixer) -> dict:
    rate = mixer.rate
    rows, by_scene = {}, defaultdict(list)
    scene_of = {i.id: s.id for s in script.scenes for i in s.items if hasattr(i, "speaker")}
    for clip in timeline.voices():
        mono = mixer.signal(clip)
        stereo = mixer.voice(clip)
        dry_c = spectral_centroid(mono, rate)
        head = stereo[:len(mono)].mean(axis=1)
        rms_dry, rms_head = float(np.sqrt(np.mean(mono ** 2))) + 1e-12, float(np.sqrt(np.mean(head ** 2))) + 1e-12
        tail = stereo[len(mono) + int(0.03 * rate):len(mono) + int(0.13 * rate)]
        dry_only = mixer.rooms.process(mono, clip.perspective or mixer.rooms.s.default_perspective, "none", clip.pan)
        wet_energy = max(float(np.sum(stereo ** 2)) - float(np.sum(dry_only ** 2)), 1e-18)
        row = {"perspective": clip.perspective, "space": clip.space, "centroid_hz": round(spectral_centroid(head, rate)), "centroid_change_hz": round(spectral_centroid(head, rate) - dry_c),
               "level_change_db": round(20 * np.log10(rms_head / rms_dry), 1),
               "room_to_voice_db": round(10 * np.log10(wet_energy / float(np.sum(dry_only ** 2))), 1),
               "tail_db_under_voice": round(20 * np.log10(float(np.sqrt(np.mean(tail ** 2))) / rms_head + 1e-12), 1) if len(tail) else None}
        rows[clip.ref] = row
        by_scene[scene_of[clip.ref]].append(row)
    summary = {s: {"perspectives": sorted({r["perspective"] for r in v}), "centroid_hz": spread([r["centroid_hz"] for r in v]), "level_change_db": spread([r["level_change_db"] for r in v])}
               for s, v in by_scene.items()}
    return {"per_line": rows, "per_scene": summary}


def loudness_report(timeline, mixer, mix_path: str | None) -> dict:
    rows = {}
    for clip in timeline.voices():
        lufs, peak = mixer.measured(clip.path)
        rows[clip.ref] = {"take_lufs": None if lufs is None else round(lufs, 1), "gain_db": round(mixer.voice_gain_db(clip), 1),
                          "after_lufs": None if lufs is None else round(lufs + mixer.voice_gain_db(clip), 1)}
    values = [r["after_lufs"] for r in rows.values() if r["after_lufs"] is not None]
    out = {"per_take": rows, "after_gain_spread_lu": spread(values)}
    if mix_path:
        lufs, peak = media.measure_loudness(mix_path)
        out["mix_lufs"], out["mix_true_peak_dbtp"] = lufs, peak
    return out


def matching_report(script, report, hash_: str, narrators: set[str]) -> dict:
    """Do the voices of a scene share one space: per scene the spread (sd over the voices) of loudness, pause floor and the band levels, of the original takes and of the matched takes."""
    per_scene = {}
    for scene in script.scenes:
        lines = [i.id for i in scene.items if hasattr(i, "speaker") and i.id not in narrators]
        before, after = scene_spread(report.before, report.voice_of, lines), scene_spread(report.after, report.voice_of, lines)
        if before and after:
            per_scene[scene.id] = {"before": {k: round(v, 2) for k, v in before.items()}, "after": {k: round(v, 2) for k, v in after.items()}}
    return {"matching_hash": hash_, "target_bands_db": [round(v, 1) for v in report.target], "corrections_db": {v: [round(x, 1) for x in c] for v, c in report.corrections.items()}, "per_scene": per_scene}


def mix_report(timeline, mixer, out: Path) -> dict:
    master, report = mixer.render(timeline)
    mixer.export(master, out)
    lufs, peak = media.measure_loudness(out)
    float_lufs, float_peak = media.measure_samples(master, mixer.rate)
    return {"file": str(out), "seconds": round(len(master) / mixer.rate, 1), "file_lufs": lufs, "file_true_peak_dbtp": peak, "master_lufs": float_lufs, "master_true_peak_dbtp": float_peak,
            "peak_before_limit": round(report.peak_before_limit, 3), "limited_share": round(report.limited_share, 5), "digital_gaps": report.digital_gaps,
            "layers": mixer.layer_levels(timeline)}


async def asr_report(script, takes, cfg) -> dict:
    from app.documentary.asr import FasterWhisperASR
    from app.documentary.audio import pcm16k_float32

    asr = FasterWhisperASR()
    model = asr._model("fa")
    rows = {}
    for line in script.lines():
        audio = pcm16k_float32(takes[line.id].path)
        plain = list(model.transcribe(audio, language="fa", word_timestamps=False, condition_on_previous_text=False)[0])
        primed = list(model.transcribe(audio, language="fa", word_timestamps=False, condition_on_previous_text=False, initial_prompt=HESITATION_PROMPT)[0])
        text_plain, text_primed = " ".join(s.text.strip() for s in plain), " ".join(s.text.strip() for s in primed)
        heard = [t for t in text_primed.replace("…", " ").replace(".", " ").split() if t in FILLER_TOKENS]
        rows[line.id] = {"expected_fillers": count_fillers(line.text, cfg, "fa"), "heard_filler_like_tokens": heard, "asr": text_plain, "asr_primed": text_primed, "script": line.text}
    return rows


async def listener_report(script, takes, count: int) -> dict:
    gen = get_generation_provider()
    marked = [line for line in script.lines() if line.marked and not script.characters[line.speaker].is_narrator][:count]
    out = {}
    for line in marked:
        data = "data:audio/mpeg;base64," + base64.b64encode(Path(takes[line.id].path).read_bytes()).decode()
        ask = ("You hear one line of a Persian audio drama. The intended performance: " + line.marked + " (markers are directions: unsure, sure, afraid ... are delivery states; sigh, laugh ... are body sounds). "
               'Reply JSON {"sounds_like_real_person_1to5": int, "hesitations_heard": bool, "tone_changes_inside": bool, "reads_like_text_aloud": bool, "body_sound_heard": bool, "comment": str}. Be honest, brief.')
        result = await run_agent("documentary.semantic_review.audio", gen, ask, images=[data])
        verdict, res = result if isinstance(result, tuple) else (result, None)
        out[line.id] = {"verdict": verdict, "cost_usd": getattr(res, "cost_usd", None), "tokens": [getattr(res, "input_tokens", None), getattr(res, "output_tokens", None)]}
    return out


async def main(args) -> None:
    work = Path(args.work)
    version_id = int((work / "version.txt").read_text())
    cfg = ai_config.audiodrama_settings()
    with SessionLocal() as db:
        script = ScriptParser(cfg).parse(db.get(StoryVersion, version_id).story_text, "fa")
    production = DramaProduction(Path(cfg.work_dir))
    plan = load_plan(work / "plan.json")
    production.cast(script, plan)
    reviewed = json.loads((work / "review" / "manifest.json").read_text(encoding="utf-8"))
    takes = await production.voice_all(script, reviewed["attempts"])
    mixer = Mixer(cfg.mix, cfg.seed, cfg.loudness)
    narrators = {line.id for line in script.lines() if script.characters[line.speaker].is_narrator}
    matcher = VoiceMatcher(production.work, cfg)
    matched = matcher.match(takes, narrators, measure=True, with_before=True)
    originals, takes = takes, matched.takes
    sounds = await production.sound_all(plan, mixer, script)
    timeline = TimelineBuilder(cfg).build(script, plan, takes, sounds)
    report = {"version": version_id, "seconds_of_mix": round(timeline.total, 1), "speed": speed_report(script, originals, cfg), "pauses": pause_report(script, originals, timeline),
              "space": space_report(script, timeline, mixer), "loudness": loudness_report(timeline, mixer, args.mix)}
    if args.asr:
        report["asr"] = await asr_report(script, originals, cfg)
    if args.listener:
        report["listener"] = await listener_report(script, originals, args.listener)
    report["matching"] = matching_report(script, matched.report, matcher.hash, narrators)
    if args.render:
        report["mix"] = mix_report(timeline, mixer, Path(args.render))
    (work / "measure.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k not in ("asr", "listener")} | {"speed": {k: v for k, v in report["speed"].items() if k != "per_line"}}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", required=True)
    parser.add_argument("--asr", action="store_true")
    parser.add_argument("--listener", type=int, default=0)
    parser.add_argument("--mix")
    parser.add_argument("--render")
    asyncio.run(main(parser.parse_args()))
