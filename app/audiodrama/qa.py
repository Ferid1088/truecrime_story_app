"""The engineering checks after the mix. Every finding names the one line or interaction that is faulty, and how it is repaired:
`retake` (voice that line again), `adjust` (place that interaction again with other numbers), `none` (nothing the machine can change)."""

from __future__ import annotations

import math

import numpy as np

from app.audiodrama.balance import narrator_problems
from app.audiodrama.matching import MatchReport, spread
from app.audiodrama.mixer import Mixer, MixReport
from app.audiodrama.models import DramaPlan, Finding, Script, Take
from app.audiodrama.performance import resolve
from app.audiodrama.performance_qa import performance_findings
from app.audiodrama.settings import AudioDramaConfig
from app.audiodrama.staging_qa import StagingChecker
from app.audiodrama.timeline import Timeline
from app.audiodrama.transitions import SceneKit
from app.audiodrama.vocab import INTERRUPTIONS, InteractionType
from app.core.ai_config import ai_config


class QualityChecker:
    def __init__(self, mixer: Mixer, cfg: AudioDramaConfig | None = None):
        self.cfg = cfg or ai_config.audiodrama_settings()
        self.mixer = mixer

    def check(self, script: Script, plan: DramaPlan, takes: dict[str, Take], timeline: Timeline, report: MixReport, matching: MatchReport | None = None,
              kits: dict[str, SceneKit] | None = None) -> list[Finding]:
        found: list[Finding] = []
        found += self.takes(script, takes)
        found += self._overlaps(timeline, plan)
        found += self._silences(script, timeline)
        found += self._patterns(script, plan)
        found += self._scene_gaps(script, timeline)
        found += self._interruptions(script, plan)
        found += self._loudness(timeline)
        notice = (self.cfg.disclaimer.get(script.language).text if self.cfg.disclaimer.get(script.language) else None)
        found += [Finding("narrator_formal", None, m, "none") for m in narrator_problems([i for i in script.lines() if i.text != notice], script, self.cfg)]
        found += self._clipping(report)
        found += self._digital_silence(report)
        found += performance_findings(script, self.cfg)
        if matching is not None:
            found += self.matching(script, matching)
        if kits:
            found += StagingChecker(self.cfg).check(timeline, kits)
        return found

    # -- the voices ----------------------------------------------------------------------------
    def takes(self, script: Script, takes: dict[str, Take]) -> list[Finding]:
        """The checks of the dry voices alone (before any mixing): lost words and a pace that is wrong."""
        cfg = self.cfg.checks
        found = []
        for line in script.lines():
            take = takes[line.id]
            expected = len(line.text.split())
            if len(take.words) < cfg.min_word_share * expected:
                found.append(Finding("lost_words", line.id, f"the voice's alignment found {len(take.words)} of {expected} words", "retake"))
                continue
            pace = (take.speech_end - take.speech_start) / max(1, len(take.words))
            high = self._slowest_allowed(line)
            if not cfg.min_seconds_per_word <= pace <= high:
                found.append(Finding("pace", line.id, f"{pace:.2f} s per word is outside {cfg.min_seconds_per_word}..{high:.2f}", "retake"))
        return found

    def _slowest_allowed(self, line) -> float:
        """The slowest pace a line may have: the config's limit stretched by the slowest delivery of the line (a grieving voice is slow by design) and by the silences its deliveries ask for before a segment."""
        parts = [p for p in resolve(line, self.cfg) if p.kind == "speech"]
        if not parts:
            return self.cfg.checks.max_seconds_per_word
        return self.cfg.checks.max_seconds_per_word / min(p.speed for p in parts) + sum(p.gap_before_s for p in parts) / max(1, len(line.text.split()))

    # -- overlaps --------------------------------------------------------------------------------
    def _level(self, timeline: Timeline, line_id: str, start: float, end: float) -> float:
        """The loudness (dB RMS) of one voice, as it is mixed (ducking included), between two clock times."""
        clip = timeline.voice(line_id)
        signal = self.mixer.signal(clip)
        a, b = max(0, int((start - clip.at) * self.mixer.rate)), min(len(signal), int((end - clip.at) * self.mixer.rate))
        piece = signal[a:b]
        if len(piece) == 0:
            return -120.0
        rms = float(np.sqrt(np.mean(piece.astype(np.float64) ** 2)))
        return 20 * math.log10(max(rms, 1e-6))

    def _overlaps(self, timeline: Timeline, plan: DramaPlan) -> list[Finding]:
        cfg = self.cfg.checks
        found = []
        for placement in timeline.placements:
            if placement.mode != "overlap":
                continue
            window = (placement.speech_at, min(placement.holder_end, placement.entering_end))
            achieved = max(0.0, window[1] - window[0])
            if abs(achieved - placement.planned_s) > cfg.max_planned_deviation_s:
                found.append(Finding("overlap_deviation", placement.line_id,
                                     f"{placement.type.value}: {achieved:.2f} s of overlap, {placement.planned_s:.2f} s planned",
                                     "adjust", {"amount_s": max(0.0, min(placement.planned_s, achieved))}))
                continue
            if achieved <= 0:
                continue
            holder = self._level(timeline, placement.holder_id, *window)
            entering = self._level(timeline, placement.line_id, *window)
            interaction = plan.interactions.get(placement.line_id)
            timing = self.cfg.timings[placement.type.value]
            wants_priority = (timing.duck_holder_db > 0) or (interaction is not None and interaction.duck_db)
            if min(holder, entering) - max(holder, entering) < cfg.buried_below_db:
                found.append(Finding("buried", placement.line_id, f"one voice is {max(holder, entering) - min(holder, entering):.0f} dB under the other in the overlap",
                                     "adjust", {"amount_s": min(placement.planned_s, cfg.max_clear_overlap_s)}))
            elif wants_priority and entering - holder < cfg.min_priority_db:
                found.append(Finding("priority", placement.line_id, f"the voice that comes in is only {entering - holder:.1f} dB over the one it interrupts",
                                     "adjust", {"duck_db": (timing.duck_holder_db or 0) + (cfg.min_priority_db - (entering - holder))}))
            elif achieved > cfg.max_clear_overlap_s and abs(entering - holder) < cfg.min_priority_db:
                found.append(Finding("unclear_overlap", placement.line_id, f"{achieved:.1f} s of two voices at the same level is hard to follow",
                                     "adjust", {"amount_s": cfg.max_clear_overlap_s}))
        return found

    # -- pauses ---------------------------------------------------------------------------------
    def _silences(self, script: Script, timeline: Timeline) -> list[Finding]:
        cfg = self.cfg.checks
        spans = sorted((c.at, c.end, c.ref) for c in timeline.voices())
        planned = timeline.silences + timeline.events
        found = []
        for (_, end, _), (start, _, line_id) in zip(spans, spans[1:], strict=False):
            if start - end <= cfg.max_unplanned_gap_s:
                continue
            if any(a < start and b > end for a, b in planned) or any(end - 0.01 <= a <= start for a, _ in planned):
                continue
            found.append(Finding("long_silence", line_id, f"{start - end:.1f} s of nothing before this line that no pause asked for", "adjust",
                                 {"amount_s": cfg.max_unplanned_gap_s / 2}))
        return found

    # -- patterns ---------------------------------------------------------------------------------
    def _patterns(self, script: Script, plan: DramaPlan) -> list[Finding]:
        cfg = self.cfg.checks
        lines = [line.id for line in script.lines()][1:]
        kinds = [plan.interactions[i].type if i in plan.interactions else InteractionType.NORMAL_TURN for i in lines]
        found, run = [], 0
        for index, kind in enumerate(kinds):
            run = run + 1 if index and kind == kinds[index - 1] and kind is not InteractionType.NORMAL_TURN else 1
            if run > cfg.max_same_type_run:
                found.append(Finding("repetitive", lines[index], f"{kind.value} {run} times in a row sounds mechanical", "none"))
        return found

    def _scene_gaps(self, script: Script, timeline: Timeline) -> list[Finding]:
        """Every scene after the first starts after the silence of the config; a scene without it runs into the one before."""
        floor = self.cfg.mix.scene_gap_min_s
        found = []
        for scene in script.scenes[1:]:
            first = next((i for i in scene.items if hasattr(i, "speaker")), None)
            gap = timeline.scene_gaps.get(scene.id, 0.0)
            if gap + 1e-6 < floor:
                found.append(Finding("no_scene_gap", first.id if first else None, f"{scene.id} starts after {gap:.1f} s of silence; at least {floor:g} s between scenes", "none"))
        mix, marks = self.cfg.mix, list(timeline.marks.values())
        for before, after in zip(marks, marks[1:], strict=False):
            heard = after.first_voice - before.end            # from the last voice of a scene to the first voice of the next
            cap = timeline.scene_caps.get(after.scene_id, mix.max_scene_gap_s)
            if heard > cap + 0.05:
                found.append(Finding("long_scene_gap", None, f"{after.scene_id}: {heard:.1f} s from the last voice before it to its first voice, at most {cap:g} s (owner: silences between scenes are too long)", "none"))
        return found

    def _interruptions(self, script: Script, plan: DramaPlan) -> list[Finding]:
        """A drama people talk in has people cutting each other off: fewer planned interruptions per 100 lines than the config asks for is reported."""
        lines = len(script.lines())
        if not any(a.unfinished and a.speaker != b.speaker for a, b in zip(script.lines(), script.lines()[1:], strict=False)):
            return []                     # nobody cuts anybody off in this text (a story told in turns, not a conversation): there is nothing to interrupt
        planned = sum(1 for i in plan.interactions.values() if i.type in INTERRUPTIONS)
        need = self.cfg.checks.min_interruptions_per_100_lines
        if lines and planned * 100 / lines < need:
            return [Finding("few_interruptions", None, f"{planned} planned interruptions in {lines} lines ({planned * 100 / lines:.1f} per 100); at least {need:g} per 100", "none")]
        return []

    def _loudness(self, timeline: Timeline) -> list[Finding]:
        """A take further from the target loudness than the config allows is reported with the gain the mix gives it; one the true-peak ceiling keeps from the target after the gain is reported too."""
        loud = self.mixer.loudness
        if loud is None:
            return []
        found = []
        for clip in timeline.voices():
            lufs, _ = self.mixer.measured(clip.path)
            if lufs is None:
                continue
            gain = self.mixer.normalisation_db(clip)
            if abs(lufs - loud.target_lufs) > loud.max_deviation_lu:
                found.append(Finding("take_loudness", clip.ref, f"{lufs:.1f} LUFS, {lufs - loud.target_lufs:+.1f} LU from the target {loud.target_lufs:g}: the mix gives it {gain:+.1f} dB", "none"))
            if abs(lufs + gain - loud.target_lufs) > loud.max_deviation_lu:
                found.append(Finding("loudness_not_reached", clip.ref, f"{lufs + gain:.1f} LUFS after the gain: the true-peak ceiling {loud.true_peak_db:g} dBTP stops it short of {loud.target_lufs:g}", "none"))
        return found

    def matching(self, script: Script, report: MatchReport) -> list[Finding]:
        """Do the voices of a scene share one space? Per scene, over its speaking voices (the narrator stands outside the scene): the spread of loudness, of the level of the pauses (with the shared room tone) and of
        the band levels of the matched takes, against the limits of the config (a metric only where its stage is switched on), and no voice with more than a small share of exact digital zero."""
        limits = self.cfg.matching.checks
        narrators = {line.id for line in script.lines() if script.characters[line.speaker].is_narrator}
        found = []
        for scene in script.scenes:
            lines = [item.id for item in scene.items if hasattr(item, "speaker") and item.id not in narrators]
            sd = spread(report.after, report.voice_of, lines)
            if sd is None:
                continue
            bands = [k for k in sd if k.startswith("band_")]               # from the lowest to the highest band (the reference band is 0 by construction)
            stages = self.cfg.matching
            wanted = {**({"loudness": limits.max_loudness_sd_lu} if stages.loudness.enabled else {}), **({"floor": limits.max_floor_sd_db} if stages.expander.enabled else {}),
                      **({k: (limits.max_edge_band_sd_db if k in (bands[0], bands[-1]) else limits.max_band_sd_db) for k in bands} if stages.tone.enabled else {})}
            for name, limit in wanted.items():
                if sd[name] > limit:
                    found.append(Finding("voices_not_one_space", lines[0], f"scene {scene.id}: the voices differ in {name} by sd {sd[name]:.1f} (limit {limit:g}) after the matching", "none"))
        for line, metrics in report.after.items():
            if line not in narrators and metrics.zero_share > limits.max_zero_share:
                found.append(Finding("digital_zero_voice", line, f"{metrics.zero_share:.1%} of the take is exact digital zero (limit {limits.max_zero_share:.0%})", "none"))
        return found

    def _digital_silence(self, report: MixReport) -> list[Finding]:
        """A stretch of the master that is digital zero sounds like a dropout: silence in a drama is a room (the bed or the room tone under the mix)."""
        return [Finding("digital_silence", None, f"{start:.2f}-{end:.2f} s of the master is digital zero ({end - start:.2f} s)", "none") for start, end in report.digital_gaps]

    def _clipping(self, report: MixReport) -> list[Finding]:
        cfg = self.cfg.checks
        if report.limited_share > cfg.max_limited_share:
            return [Finding("clipping", None, f"the limiter worked on {report.limited_share:.2%} of the drama (peak {report.peak_before_limit:.2f})", "none")]
        return []
