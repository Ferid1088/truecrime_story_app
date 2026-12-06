"""The timeline: every voice, sound and bed with its time on the drama's clock. One voice may come in before the last one has ended; the time of
every entry comes from the real word times of the takes, never from an estimate of the text."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.audiodrama.models import Cue, DramaPlan, Interaction, Line, Scene, Script, SoundSpec, Take
from app.audiodrama.performance import level_offset_db
from app.audiodrama.planner import InteractionPlanner, PlanError
from app.audiodrama.settings import AudioDramaConfig
from app.audiodrama.vocab import InteractionType
from app.core.ai_config import ai_config


@dataclass
class SoundFile:
    path: str
    duration: float


@dataclass
class Clip:
    track: str                      # a character's name, or "sfx" / "music"
    kind: str                       # "voice" | "sfx" | "music"
    ref: str                        # the line or cue id
    path: str
    at: float                       # clock time of the first sample used
    offset: float                   # seconds into the file where playing starts
    length: float                   # seconds of the file that are played
    gain_db: float = 0.0
    pan: float = 0.0
    perspective: str = ""             # a name of config audiodrama.space.perspectives
    space: str = ""                   # the scene's acoustic space (space.spaces)
    # Where a voice that was not told unfinished is cut off by hand (seconds from `at`), faded out over the mix's cut fade.
    cut_after: float | None = None
    # (from, to, dB) on the clock: this clip is turned down in that window, with ramps.
    ducks: list[tuple[float, float, float]] = field(default_factory=list)
    tag: str = ""                    # the line's audio tag: its tone offset in the loudness settings applies after the normalisation

    @property
    def end(self) -> float:
        return self.at + (self.cut_after if self.cut_after is not None else self.length)


@dataclass
class Bed:
    cue_id: str
    path: str
    start: float
    end: float
    gain_db: float
    duck_db: float
    kind: str


@dataclass
class Placement:
    """One change of turn: which line came in on which, how, and what the plan's numbers were."""

    line_id: str
    holder_id: str
    type: InteractionType
    planned_s: float
    mode: str
    speech_at: float
    holder_end: float               # clock time of the last word of the line before it (after a cut: the cut)
    entering_end: float


@dataclass
class Timeline:
    clips: list[Clip] = field(default_factory=list)
    beds: list[Bed] = field(default_factory=list)
    placements: list[Placement] = field(default_factory=list)
    silences: list[tuple[float, float]] = field(default_factory=list)       # pauses the script asked for and the gaps between scenes
    scene_gaps: dict[str, float] = field(default_factory=dict)              # scene id -> the silence put before it
    events: list[tuple[float, float]] = field(default_factory=list)         # sounds that hold the story
    total: float = 0.0

    def voices(self) -> list[Clip]:
        return [c for c in self.clips if c.kind == "voice"]

    def voice(self, line_id: str) -> Clip:
        return next(c for c in self.clips if c.kind == "voice" and c.ref == line_id)


class TimelineBuilder:
    def __init__(self, cfg: AudioDramaConfig | None = None):
        self.cfg = cfg or ai_config.audiodrama_settings()
        self.planner = InteractionPlanner(self.cfg)

    def _sound_gain(self, spec: SoundSpec) -> float:
        """The gain of a normalised sound: its layer's place under the voice, then the plan's offset."""
        return self.cfg.sound.gain_db(spec.layer, self.cfg.loudness.target_lufs) + spec.gain_db

    def _scene_gap(self, last: Line, scene: Scene, script: Script) -> float:
        """The silence before a scene: the longer, the heavier the last line before it, and longest before a jump in time (a scene that opens with the narrator)."""
        mix = self.cfg.mix
        first = next((i for i in scene.items if isinstance(i, Line)), None)
        jump = first is not None and script.characters[first.speaker].is_narrator
        heavy = len(last.text.split()) >= mix.long_line_words
        weight = min(1.0, 0.5 * jump + 0.5 * heavy + 0.25)
        return mix.scene_gap_min_s + weight * (mix.scene_gap_max_s - mix.scene_gap_min_s)

    def build(self, script: Script, plan: DramaPlan, takes: dict[str, Take], sounds: dict[str, SoundFile]) -> Timeline:
        mix = self.cfg.mix
        tl = Timeline()
        cursor = 0.0
        prev: tuple[Line, Take, float, Clip] | None = None        # the last line, its take, the clock time of its second 0, its clip
        cue_since_line = False
        cue_time: dict[str, float] = {}
        open_beds: list[tuple[Cue, float, str]] = []              # cue, start, scene id
        scene_end: dict[str, float] = {}
        scene_start: dict[str, float] = {}

        for scene_index, scene in enumerate(script.scenes):
            if scene_index and prev is not None:
                gap = self._scene_gap(prev[0], scene, script)
                tl.silences.append((cursor, cursor + gap))
                tl.scene_gaps[scene.id] = gap
                cursor += gap
                cue_since_line = True                 # a new scene never cuts in on the last line of the one before
            scene_start[scene.id] = cursor
            for item in scene.items:
                if isinstance(item, Cue):
                    cue_time[item.id] = cursor
                    cue_since_line = True
                    if item.kind == "silence":
                        tl.silences.append((cursor, cursor + (item.seconds or 0.0)))
                        cursor += item.seconds or 0.0
                        continue
                    spec = plan.sounds.get(item.id)
                    if spec is None:
                        raise PlanError(f"{item.id}: the plan has no sound for this cue")
                    file = sounds[item.id]
                    if spec.role == "bed":
                        open_beds.append((item, cursor, scene.id))
                        continue
                    length = min(file.duration, spec.seconds)
                    tl.clips.append(Clip(track=item.kind, kind=item.kind, ref=item.id, path=file.path, at=cursor, offset=0.0, length=length,
                                         gain_db=self._sound_gain(spec)))
                    hold = min(length, mix.event_block_max_s)
                    tl.events.append((cursor, cursor + hold))
                    cursor += hold
                    continue
                character = script.characters[item.speaker]
                take = takes[item.id]
                offset = max(0.0, take.speech_start - mix.lead_pad_s)
                if prev is None:
                    speech_at, interaction, holder_end = cursor + take.speech_start - offset, None, 0.0       # the pad before the first word starts at the cursor
                else:
                    holder_line, holder_take, holder_origin, holder_clip = prev
                    interaction = plan.interactions.get(item.id) or Interaction(item.id, InteractionType.NORMAL_TURN, "the next turn")
                    timing = self.cfg.timings[interaction.type.value]
                    holder_char = script.characters[holder_line.speaker]
                    if item.continues and holder_line.speaker == item.speaker:
                        amount = 0.0 if cue_since_line else mix.continue_gap_s
                        speech_at = cursor + amount if cue_since_line else holder_origin + holder_take.speech_end + amount
                        mode = "gap"
                    else:
                        amount = self.planner.amount(interaction, character, holder_char, item)
                        if timing.mode == "gap" and len(holder_line.text.split()) >= mix.long_line_words:
                            amount += mix.long_line_gap_extra_s              # a long, heavy line is held for a beat
                        speech_at = self.planner.entry(interaction, timing, holder_origin, holder_take, amount)
                        mode = timing.mode
                        if cue_since_line:
                            speech_at = max(speech_at, cursor)
                    if not cue_since_line and not (item.continues and holder_line.speaker == item.speaker):
                        cut = self.planner.cuts_holder(interaction, timing, holder_line, holder_take)
                        if cut is not None:
                            holder_clip.cut_after = cut + self.cfg.mix.tail_pad_s - holder_clip.offset
                        duck = self.planner.duck_of(interaction, timing)
                        if duck > 0 and mode == "overlap":
                            holder_clip.ducks.append((speech_at, holder_clip.end, duck))
                    holder_end = holder_origin + (holder_take.speech_end if holder_clip.cut_after is None else holder_clip.cut_after + holder_clip.offset)
                origin = speech_at - take.speech_start
                length = min(take.duration, take.speech_end + mix.tail_pad_s) - offset
                clip = Clip(track=character.key, kind="voice", ref=item.id, path=take.path, at=origin + offset, offset=offset, length=length,
                            gain_db=level_offset_db(item, self.cfg), pan=character.pan, perspective=item.perspective or character.perspective, space=scene.space or self.cfg.space.default_space, tag=item.tag)
                tl.clips.append(clip)
                if prev is not None and interaction is not None:
                    tl.placements.append(Placement(
                        line_id=item.id, holder_id=prev[0].id, type=interaction.type, planned_s=amount,
                        mode=mode, speech_at=speech_at, holder_end=holder_end, entering_end=origin + take.speech_end))
                cursor = max(cursor, origin + take.speech_end)
                prev = (item, take, origin, clip)
                cue_since_line = False
            scene_end[scene.id] = cursor
        tl.total = max([cursor] + [c.end for c in tl.clips]) + mix.bed_fade_s
        for scene in script.scenes:
            space = scene.space or self.cfg.space.default_space
            room = sounds.get(f"room:{space}")
            if room is not None:
                tl.beds.append(Bed(cue_id=f"room:{scene.id}", path=room.path, start=scene_start[scene.id], end=max(scene_end[scene.id], scene_start[scene.id] + 1.0),
                                   gain_db=self.cfg.sound.gain_db("bed", self.cfg.loudness.target_lufs), duck_db=self.cfg.sound.duck.db, kind="room"))
        for cue, start, scene_id in open_beds:
            spec = plan.sounds[cue.id]
            end = {"scene_end": scene_end[scene_id], "script_end": tl.total}.get(spec.until)
            if end is None:
                if spec.until not in cue_time:
                    raise PlanError(f"{cue.id}: the bed ends at {spec.until!r}, which is no cue")
                end = cue_time[spec.until]
            tl.beds.append(Bed(cue_id=cue.id, path=sounds[cue.id].path, start=start, end=max(end, start + 1.0), gain_db=self._sound_gain(spec),
                               duck_db=spec.duck_db, kind=cue.kind))
        return tl
