"""The measurement report of a drama mixed from scene cards: every metric of the master design that a machine can measure, with its value, its threshold and a verdict (pass, warn, fail), and the plain list of what no machine
can judge. It only measures: it changes nothing and pays for nothing."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path

from app.audiodrama import media
from app.audiodrama.cards import CastPlan, SceneCard
from app.audiodrama.dialogue_qa import DialogueChecker
from app.audiodrama.mixer import Mixer
from app.audiodrama.models import Line, Script
from app.audiodrama.production import RenderResult
from app.audiodrama.settings import AudioDramaConfig
from app.audiodrama.spots import plain
from app.audiodrama.timeline import Timeline


def verdict(value: float | None, low: float | None = None, high: float | None = None) -> str:
    if value is None:
        return "not measured"
    return "pass" if (low is None or value >= low) and (high is None or value <= high) else "fail"


def _with_beds(timeline, kind: str):
    """The timeline with only the beds of one kind (ambience or music), so that each layer is measured alone."""
    return Timeline(clips=timeline.clips, beds=[b for b in timeline.beds if b.kind == kind], total=timeline.total)


class DramaReport:
    def __init__(self, cfg: AudioDramaConfig, language: str, mode: str = ""):
        self.mode = mode
        self.cfg, self.language = cfg, language

    def build(self, result: RenderResult, script: Script, cards: list[SceneCard], cast: CastPlan, records: list[dict]) -> dict:
        mixer = Mixer(self.cfg.mix, self.cfg.seed, self.cfg.loudness)
        timeline = result.timeline
        lufs, peak = media.measure_loudness(str(result.path))
        layers = mixer.layer_levels(_with_beds(timeline, "bed"))
        music = mixer.layer_levels(_with_beds(timeline, "music"))
        music_lufs = mixer.beds_lufs_while_speaking(_with_beds(timeline, "music"))
        music_under = None if music_lufs is None or layers["voices_lufs"] is None else music_lufs - layers["voices_lufs"]
        rows = [self._metric("master loudness (LUFS)", lufs, f"{self.cfg.loudness.target_lufs - self.cfg.report.loudness_tolerance_lu:g}..{self.cfg.loudness.target_lufs + self.cfg.report.loudness_tolerance_lu:g}", verdict(lufs, self.cfg.loudness.target_lufs - self.cfg.report.loudness_tolerance_lu, self.cfg.loudness.target_lufs + self.cfg.report.loudness_tolerance_lu)),
                self._metric("master true peak (dBTP, file)", peak, f"<= {self.cfg.mix.true_peak_db:g}", verdict(peak, None, self.cfg.mix.true_peak_db + 0.2)),
                self._metric("ambience beds under voices, ducked (LU)", layers["beds_lu_under_voices"], self._range(self.cfg.report.ambience_ducked_lu, " (the bed level plus the duck)"), verdict(layers["beds_lu_under_voices"], *self.cfg.report.ambience_ducked_lu)),
                self._metric("ambience beds under voices, unducked (LU)", layers["beds_unducked_lu_under_voices"], self._range(self.cfg.report.ambience_unducked_lu), verdict(layers["beds_unducked_lu_under_voices"], *self.cfg.report.ambience_unducked_lu)),
                self._metric("music under speech (LU under the voices, ducked, only while someone speaks)", music_under, f"<= {self.cfg.report.music_under_speech_max_lu:g}", verdict(music_under, None, self.cfg.report.music_under_speech_max_lu)),
                self._metric("digital-zero gaps over 0.2 s", len(result.report.digital_gaps), "0", verdict(len(result.report.digital_gaps), None, 0)),
                self._metric("limited share of samples", result.report.limited_share, f"<= {self.cfg.checks.max_limited_share:g}", verdict(result.report.limited_share, None, self.cfg.checks.max_limited_share))]
        pauses = result.noise.get("master_pauses")
        rows.append(self._metric("hiss band of the master in its pauses (dBFS, 4-16 kHz)", pauses, f"<= {self.cfg.checks.max_pause_hf_dbfs:g}", verdict(pauses, None, self.cfg.checks.max_pause_hf_dbfs), "layers: " + ", ".join(f"{k} {v:.1f}" for k, v in result.noise.items() if v is not None)))
        rows += self._staging(result, script, cards)
        rows += self._words(script, cards, cast)
        rows += self._states(records)
        return {"seconds": timeline.total, "metrics": rows, "scenes": self._scenes(timeline, cards), "layers": layers, "music_layers": music, "sound_list": self.sound_list(timeline, script, cards), "sound_checks": [asdict(h) for h in result.sound_checks], "qa_findings": [f"{f.kind} {f.line_id or ''}: {f.message}" for f in result.findings],
                "fixed": [f"{f.kind} {f.line_id or ''}" for f in result.fixed], "paid_characters": result.paid_characters, "not_judgeable": self.not_judgeable()}

    @staticmethod
    def _range(bounds: tuple[float, float], note: str = "") -> str:
        return f"{bounds[0]:g}..{bounds[1]:g}{note}"

    @staticmethod
    def _metric(name: str, value, threshold: str, result: str, note: str = "") -> dict:
        return {"metric": name, "value": round(value, 3) if isinstance(value, float) else value, "threshold": threshold, "verdict": result, "note": note}

    def _scenes(self, timeline, cards: list[SceneCard]) -> list[dict]:
        out = []
        for index, card in enumerate(cards, 1):
            mark = timeline.marks[f"S{index}"]
            out.append({"scene": f"S{index}", "card": card.id, "tier": card.tier, "function": card.function, "location": card.location, "time_layer": card.time_layer, "transition": mark.transition,
                        "start_s": round(mark.start, 1), "voices_s": round(mark.end - mark.first_voice, 1), "first_voice_after_s": round(mark.first_voice - mark.start, 1), "spots": len(mark.spots), "walla": len(mark.walla),
                        "murmur": mark.murmur, "music": [m[0] for m in mark.music]})
        return out

    def _staging(self, result: RenderResult, script: Script, cards: list[SceneCard]) -> list[dict]:
        """Spot count per scene, repeats, the share of spots that a line (or the card's movements) gives a reason for and that stand at that line, the share of speech that has music beneath, and what the
        listener heard of the library's sounds."""
        timeline, rules, report = result.timeline, self.cfg.staging.spots, self.cfg.report
        lines = {i.id: i.text for scene in script.scenes for i in scene.items if isinstance(i, Line)}
        marks = [(f"S{index}", card, timeline.marks[f"S{index}"]) for index, card in enumerate(cards, 1) if not card.is_bridge]
        counts = {scene_id: len(mark.spots) for scene_id, _, mark in marks}
        repeats, motivated, total = 0, 0, 0
        for number, (_, card, mark) in enumerate(marks):
            names = [m.spot for m in mark.spots]
            repeats += len(names) - len(set(names))
            if number and marks[number - 1][1].location == card.location:
                repeats += len({m.spot for m in mark.spots if m.source != "card"} & {m.spot for m in marks[number - 1][2].spots})
            for m in mark.spots:
                total += 1
                voice = timeline.voice(m.line_id)
                reasoned = plain(m.quote) in plain(lines[m.line_id]) if m.source == "line" else any(plain(m.quote) in plain(x) for x in card.movements)
                at_line = voice.at - rules.before_s - 0.1 <= m.at <= voice.end + 0.1
                motivated += bool(reasoned and at_line and len(plain(m.quote)) >= rules.min_quote_chars)
        speech = Mixer.speech_intervals(timeline)
        music_spans: list[list[float]] = []
        for a, b in sorted((b.start, b.end) for b in timeline.beds if b.kind == "music"):
            if music_spans and a <= music_spans[-1][1]:
                music_spans[-1][1] = max(music_spans[-1][1], b)
            else:
                music_spans.append([a, b])
        under = sum(max(0.0, min(b, e) - max(a, s)) for a, b in speech for s, e in music_spans)
        talk = sum(b - a for a, b in speech)
        share = under / talk if talk else 0.0
        spans = sorted((a, b) for m in timeline.marks.values() for _, a, b in m.music)
        merged: list[list[float]] = []
        for a, b in spans:
            if merged and a <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        music_share = sum(b - a for a, b in merged) / timeline.total if timeline.total else 0.0
        heard = result.sound_checks
        rejected = [h for h in heard if not h.accepted]
        most = max(counts.values(), default=0)
        value = motivated / total if total else None
        return [self._metric("spots per scene (most)", most, f"<= {report.max_spots_per_scene}", verdict(most, None, report.max_spots_per_scene), "per scene: " + ", ".join(f"{k} {v}" for k, v in counts.items())),
                self._metric("spot repeats (in a scene, or in the next scene of the same place)", repeats, f"<= {report.max_spot_repeats}", verdict(repeats, None, report.max_spot_repeats)),
                self._metric("spots with a reason in their line, placed at that line (share)", value, f">= {report.min_motivated_spot_share:g}", verdict(value, report.min_motivated_spot_share, None), f"{motivated} of {total}"),
                self._metric("music under speech (share of the speech with music beneath)", share, f"<= {report.max_music_share_under_speech:g}", verdict(share, None, report.max_music_share_under_speech)),
                self._metric("music share of the runtime (a music cue or underscore is playing)", round(music_share, 3), "", "info", f"{len(spans)} cues, {sum(b - a for a, b in merged):.0f} s of {timeline.total:.0f} s"),
                self._metric("library sounds heard by the listener", len(heard), "", "info" if heard else "not measured", f"{len(heard) - len(rejected)} accepted, {len(rejected)} rejected: " + "; ".join(f"{h.cue_id} v{h.variant} ({h.why})" for h in rejected))]

    @staticmethod
    def sound_list(timeline, script: Script, cards: list[SceneCard]) -> list[dict]:
        """For each scene what is heard besides the voices and why: the bed, the murmur (people about), each spot with its line and quote, the music."""
        lines = {i.id: i.text for scene in script.scenes for i in scene.items if isinstance(i, Line)}
        out = []
        for index, card in enumerate(cards, 1):
            mark = timeline.marks[f"S{index}"]
            out.append({"scene": f"S{index}", "location": card.location, "bed": mark.bed_start is not None, "murmur": mark.murmur, "background_lines": len(mark.walla),
                        "spots": [{"spot": m.spot, "line": m.line_id, "when": m.when, "at_s": round(m.at, 1), "quote": m.quote, "line_text": lines[m.line_id]} for m in mark.spots],
                        "music": [{"motif": n, "from_s": round(a, 1), "to_s": round(b, 1)} for n, a, b in mark.music]})
        return out

    def _words(self, script: Script, cards: list[SceneCard], cast: CastPlan) -> list[dict]:
        checker = DialogueChecker(self.cfg, self.language, self.mode)
        rows, spoken_words, narrator_words, hard, vocatives = [], 0, 0, 0, []
        for scene, card in zip(script.scenes, cards, strict=True):
            lines = [i for i in scene.items if hasattr(i, "speaker")]
            narrator = sum(len(i.text.split()) for i in lines if script.characters[i.speaker].is_narrator)
            narrator_words += narrator
            spoken_words += sum(len(i.text.split()) for i in lines) - narrator
            if not card.is_bridge:
                found = checker.scene(scene, script, card, cast)
                hard += len(found.hard)
                vocatives.append((card.id, found.hard))
        share = narrator_words / max(1, narrator_words + spoken_words)
        low, high = (self.cfg.perspective.narrator_min_share, self.cfg.perspective.narrator_max_share) if self.mode else (None, self.cfg.narrator_limits.share_max)
        rows.append(self._metric("narrator share of the words", share, f"{low:g}..{high:g}" if low else f"<= {high:g}", verdict(share, low, high)))
        from app.audiodrama.performance import count_fillers
        per_role = []
        for key, character in script.characters.items():
            mine = [i for i in script.lines() if i.speaker == key]
            if character.is_narrator or not mine:
                continue
            filled = sum(1 for i in mine if count_fillers(i.text, self.cfg, self.language))
            words = sum(len(i.text.split()) for i in mine)
            per_role.append(f"{key}: {filled} of {len(mine)} lines, {sum(count_fillers(i.text, self.cfg, self.language) for i in mine) * 100 / max(1, words):.1f} per 100 words")
        rows.append(self._metric("lines with a filler or hesitation sound, per character (the narrator stays clean)", len(per_role), "", "info", "; ".join(per_role)))
        rows.append(self._metric("hard dialogue-check findings in the finished text", hard, "0", verdict(hard, None, 0), "; ".join(f"{c}: {h}" for c, h in vocatives if h)[:300]))
        return rows

    def _states(self, records: list[dict]) -> list[dict]:
        if not records:
            return []
        rows = []
        by_role: dict[str, list[dict]] = defaultdict(list)
        for r in records:
            by_role[r["role"]].append(r)
        family = [r for r in records if r["phase"] == "after_death" and r["layer"] == "present" and r["grief_class"] == "close_family"]
        if family:
            share = sum(1 for r in family if r["out"]["G"] >= self.cfg.states.grief_share_G) / len(family)
            rows.append(self._metric("close-family lines after the death carrying grief", share, f">= {self.cfg.states.grief_share_min:g}", verdict(share, self.cfg.states.grief_share_min)))
        steps = [abs(b["out"]["T"] - a["out"]["T"]) for rs in by_role.values() for a, b in zip(rs, rs[1:], strict=False)]
        if steps:
            rows.append(self._metric("largest tears step between two lines of a person", max(steps), f"<= {self.cfg.states.steps.dT_up_triggered:g}", verdict(max(steps), None, self.cfg.states.steps.dT_up_triggered)))
        rows.append(self._metric("state records", len(records), "", "info", "per role: " + ", ".join(f"{k} {len(v)}" for k, v in by_role.items())))
        return rows

    @staticmethod
    def not_judgeable() -> list[str]:
        return ["whether a scene feels prepared", "whether grief sounds like grief and not like strain", "whether a sob is a sob", "whether the Persian is natural and the register fits the age",
                "whether the background voices sound like Persian people", "whether the court is recognised", "whether the past sounds relaxed", "whether the music and the time changes are 'our style'",
                "whether the voices share a room by ear (the metrics show equal levels, floors and tone, not a room)", "whether any invented family line is acceptable"]

    @staticmethod
    def markdown(report: dict) -> str:
        lines = ["| metric | value | threshold | verdict | note |", "|---|---|---|---|---|"]
        lines += [f"| {m['metric']} | {m['value']} | {m['threshold']} | {m['verdict']} | {m['note']} |" for m in report["metrics"]]
        return "\n".join(lines)


def save(report: dict, path: Path) -> None:
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

