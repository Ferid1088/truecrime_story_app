"""The measurement report of a drama mixed from scene cards: every metric of the master design that a machine can measure, with its value, its threshold and a verdict (pass, warn, fail), and the plain list of what no machine
can judge. It only measures: it changes nothing and pays for nothing."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from app.audiodrama import media
from app.audiodrama.cards import CastPlan, SceneCard
from app.audiodrama.dialogue_qa import DialogueChecker
from app.audiodrama.mixer import Mixer
from app.audiodrama.models import Script
from app.audiodrama.production import RenderResult
from app.audiodrama.settings import AudioDramaConfig
from app.audiodrama.timeline import Timeline


def verdict(value: float | None, low: float | None = None, high: float | None = None) -> str:
    if value is None:
        return "not measured"
    return "pass" if (low is None or value >= low) and (high is None or value <= high) else "fail"


def _with_beds(timeline, kind: str):
    """The timeline with only the beds of one kind (ambience or music), so that each layer is measured alone."""
    return Timeline(clips=timeline.clips, beds=[b for b in timeline.beds if b.kind == kind], total=timeline.total)


class DramaReport:
    def __init__(self, cfg: AudioDramaConfig, language: str):
        self.cfg, self.language = cfg, language

    def build(self, result: RenderResult, script: Script, cards: list[SceneCard], cast: CastPlan, records: list[dict]) -> dict:
        mixer = Mixer(self.cfg.mix, self.cfg.seed, self.cfg.loudness)
        timeline = result.timeline
        lufs, peak = media.measure_loudness(str(result.path))
        layers = mixer.layer_levels(_with_beds(timeline, "bed"))
        music = mixer.layer_levels(_with_beds(timeline, "music"))
        rows = [self._metric("master loudness (LUFS)", lufs, f"{self.cfg.loudness.target_lufs - self.cfg.report.loudness_tolerance_lu:g}..{self.cfg.loudness.target_lufs + self.cfg.report.loudness_tolerance_lu:g}", verdict(lufs, self.cfg.loudness.target_lufs - self.cfg.report.loudness_tolerance_lu, self.cfg.loudness.target_lufs + self.cfg.report.loudness_tolerance_lu)),
                self._metric("master true peak (dBTP, file)", peak, f"<= {self.cfg.mix.true_peak_db:g}", verdict(peak, None, self.cfg.mix.true_peak_db + 0.2)),
                self._metric("ambience beds under voices, ducked (LU)", layers["beds_lu_under_voices"], self._range(self.cfg.report.ambience_ducked_lu, " (bed -15..-18 plus the 3 dB duck)"), verdict(layers["beds_lu_under_voices"], *self.cfg.report.ambience_ducked_lu)),
                self._metric("ambience beds under voices, unducked (LU)", layers["beds_unducked_lu_under_voices"], self._range(self.cfg.report.ambience_unducked_lu), verdict(layers["beds_unducked_lu_under_voices"], *self.cfg.report.ambience_unducked_lu)),
                self._metric("music underscores under voices, ducked (LU)", music["beds_lu_under_voices"], self._range(self.cfg.report.music_ducked_lu, " (underscore -10..-14 plus the duck)"), verdict(music["beds_lu_under_voices"], *self.cfg.report.music_ducked_lu)),
                self._metric("digital-zero gaps over 0.2 s", len(result.report.digital_gaps), "0", verdict(len(result.report.digital_gaps), None, 0)),
                self._metric("limited share of samples", result.report.limited_share, f"<= {self.cfg.checks.max_limited_share:g}", verdict(result.report.limited_share, None, self.cfg.checks.max_limited_share))]
        rows += self._words(script, cards, cast)
        rows += self._states(records)
        return {"seconds": timeline.total, "metrics": rows, "scenes": self._scenes(timeline, cards), "layers": layers, "music_layers": music, "qa_findings": [f"{f.kind} {f.line_id or ''}: {f.message}" for f in result.findings],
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
                        "music": [m[0] for m in mark.music]})
        return out

    def _words(self, script: Script, cards: list[SceneCard], cast: CastPlan) -> list[dict]:
        checker = DialogueChecker(self.cfg, self.language)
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
        rows.append(self._metric("narrator share of the words", share, f"<= {self.cfg.narrator_limits.share_max:g}", verdict(share, None, self.cfg.narrator_limits.share_max)))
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

