"""Checks of a drama made from scene cards that the numbers of the timeline can answer: every played scene has its bed under it before the first voice, a spot and a background voice in its first 15 seconds,
a time-layer change has the transition that marks it, and the music has the count of cues the config asks for. Measurement of loudness is the report's, not these checks'."""

from __future__ import annotations

from app.audiodrama.models import Finding
from app.audiodrama.settings import AudioDramaConfig
from app.audiodrama.timeline import Timeline
from app.audiodrama.transitions import SceneKit


class StagingChecker:
    def __init__(self, cfg: AudioDramaConfig):
        self.cfg = cfg

    def check(self, timeline: Timeline, kits: dict[str, SceneKit]) -> list[Finding]:
        found: list[Finding] = []
        previous: SceneKit | None = None
        for scene_id, kit in kits.items():
            mark = timeline.marks[scene_id]
            if kit.bridge:
                continue
            recipe = self.cfg.transitions[kit.transition]
            window = mark.start + self.cfg.entry.first_scene_s
            if mark.bed_start is None:
                found.append(Finding("kit_bed", None, f"{scene_id} ({kit.card_id}): no bed under the scene", "none"))
            elif mark.first_voice - mark.bed_start < recipe.bed_lead_s - 0.01:
                found.append(Finding("kit_bed", None, f"{scene_id}: the bed starts {mark.first_voice - mark.bed_start:.1f} s before the first voice, the transition {kit.transition} asks {recipe.bed_lead_s:g}", "none"))
            if not mark.spots or mark.spots[0] > window:
                found.append(Finding("kit_spot", None, f"{scene_id}: no spot in the first {self.cfg.entry.first_scene_s:g} s", "none"))
            if (kit.walla or not kit.walla_reason) and not any(t <= window for t in mark.walla):
                found.append(Finding("kit_walla", None, f"{scene_id}: no background voice in the first {self.cfg.entry.first_scene_s:g} s (and no reason)", "none"))
            if previous is not None and previous.time_layer != kit.time_layer:
                want = self.cfg.cards.to_past if kit.time_layer == "past" else self.cfg.cards.to_present
                if kit.transition != want:
                    found.append(Finding("transition_type", None, f"{scene_id}: a change of the time layer with the transition {kit.transition!r}, not {want!r}", "none"))
            previous = kit
        found += self._music(timeline)
        return found

    def _music(self, timeline: Timeline) -> list[Finding]:
        cues = sum(len(m.music) for m in timeline.marks.values())
        per_five = cues / (timeline.total / 300) if timeline.total else 0.0
        low, high = self.cfg.music.cues_per_5_min_min, self.cfg.music.cues_per_5_min_max
        if cues and not low <= per_five <= high:
            return [Finding("music_count", None, f"{cues} music cues in {timeline.total / 60:.1f} min: {per_five:.1f} per 5 minutes, the config asks for {low:g}-{high:g}", "none")]
        return []
