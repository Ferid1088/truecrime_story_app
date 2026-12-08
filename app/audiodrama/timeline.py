"""The timeline: every voice, sound and bed with its time on the drama's clock. One voice may come in before the last one has ended; the time of
every entry comes from the real word times of the takes, never from an estimate of the text."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.audiodrama.models import Cue, DramaPlan, Interaction, Line, Scene, Script, SoundSpec, Take
from app.audiodrama.performance import level_offset_db
from app.audiodrama.planner import InteractionPlanner, PlanError
from app.audiodrama.settings import AudioDramaConfig
from app.audiodrama.transitions import SceneKit, TransitionPlanner
from app.audiodrama.vocab import INTERRUPTIONS, InteractionType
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
    # A clip that fades in from `fade_in_from` (a fraction of its level) over `fade_in_s` (a past scene that begins inside a running conversation) and out over `fade_out_s` at its end.
    fade_in_s: float = 0.0
    fade_in_from: float = 1.0
    fade_out_s: float = 0.0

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
    fade_in_s: float | None = None        # None: the mix's bed fade
    fade_out_s: float | None = None


@dataclass
class SpotMark:
    """A spot on the clock with the reason it was placed for: its line, when against the line, the words that give the reason."""

    spot: str
    line_id: str
    when: str
    quote: str
    source: str
    at: float
    length: float


@dataclass
class SceneMark:
    """Where a scene stands on the clock and what its kit made of its first seconds (the checks and the report read it)."""

    scene_id: str
    start: float
    first_voice: float
    end: float
    transition: str = ""
    bed_start: float | None = None
    spots: list[SpotMark] = field(default_factory=list)
    murmur: bool = False
    walla: list[float] = field(default_factory=list)
    music: list[tuple[str, float, float]] = field(default_factory=list)       # (motif or "sting", from, to)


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
    scene_caps: dict[str, float] = field(default_factory=dict)              # scene id -> the longest silence from the last voice before it to its first voice that was allowed (marked jumps may pause longer)
    events: list[tuple[float, float]] = field(default_factory=list)         # sounds that hold the story
    marks: dict[str, SceneMark] = field(default_factory=dict)               # scene id -> its place and kit (only for a drama made from scene cards)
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

    def build(self, script: Script, plan: DramaPlan, takes: dict[str, Take], sounds: dict[str, SoundFile], kits: dict[str, SceneKit] | None = None,
              walla: dict[str, Take] | None = None) -> Timeline:
        """The timeline of the drama. With `kits` (a drama made from scene cards: the transitions, beds, spots, music and background voices of each scene) the scenes are joined by their transitions and
        staged by `SceneStager`; without, by the old gaps and cues."""
        mix = self.cfg.mix
        transitions = TransitionPlanner(self.cfg)
        tl = Timeline()
        first_voice: dict[str, float] = {}
        last_clip: dict[str, Clip] = {}
        cursor = 0.0
        prev: tuple[Line, Take, float, Clip] | None = None        # the last line, its take, the clock time of its second 0, its clip
        cue_since_line = False
        cue_time: dict[str, float] = {}
        open_beds: list[tuple[Cue, float, str]] = []              # cue, start, scene id
        scene_end: dict[str, float] = {}
        scene_start: dict[str, float] = {}

        for scene_index, scene in enumerate(script.scenes):
            kit = kits[scene.id] if kits else None
            gap = lead = 0.0
            if scene_index and prev is not None:
                gap = transitions.gap_after(kits[script.scenes[scene_index - 1].id], kit)[2] if kit else self._scene_gap(prev[0], scene, script)
            if kit:
                lead = transitions.lead(kit, scene_index == 0)
            if kit and scene_index and gap + lead > 0:
                marked = kit.transition in mix.marked_transitions or kits[script.scenes[scene_index - 1].id].act_end
                cap = mix.max_marked_scene_gap_s if marked else mix.max_scene_gap_s       # the silence from the last voice to the next scene's first voice is short unless the story pauses on purpose
                tl.scene_caps[scene.id] = cap
                if gap + lead > cap:
                    gap, lead = gap * cap / (gap + lead), lead * cap / (gap + lead)
            if scene_index and prev is not None:
                tl.silences.append((cursor, cursor + gap))
                tl.scene_gaps[scene.id] = gap
                cursor += gap
                cue_since_line = True                 # a new scene never cuts in on the last line of the one before
            scene_start[scene.id] = cursor
            if kit:
                tl.silences.append((cursor, cursor + lead))
                cursor += lead
                cue_since_line = True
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
                        if interaction.type in INTERRUPTIONS and mode == "overlap":
                            holder_clip.fade_out_s = max(holder_clip.fade_out_s, min(holder_clip.length, holder_clip.end - speech_at))      # the interrupted line's tail fades away under the interrupter
                        duck = self.planner.duck_of(interaction, timing)
                        if duck > 0 and mode == "overlap":
                            holder_clip.ducks.append((speech_at, holder_clip.end, duck))
                    holder_end = holder_origin + (holder_take.speech_end if holder_clip.cut_after is None else holder_clip.cut_after + holder_clip.offset)
                origin = speech_at - take.speech_start
                length = min(take.duration, take.speech_end + mix.tail_pad_s) - offset
                clip = Clip(track=character.key, kind="voice", ref=item.id, path=take.path, at=origin + offset, offset=offset, length=length,
                            gain_db=level_offset_db(item, self.cfg), pan=character.pan, perspective=item.perspective or character.perspective, space=scene.space or self.cfg.space.default_space, tag=item.tag)
                tl.clips.append(clip)
                if kit and scene.id not in first_voice:
                    first_voice[scene.id] = clip.at + (take.speech_start - offset)
                    recipe = self.cfg.transitions["opening" if scene_index == 0 else kit.transition]
                    if recipe.rise_s:
                        clip.fade_in_s, clip.fade_in_from = recipe.rise_s, recipe.first_level
                if kit and kit.time_layer == "past":
                    clip.gain_db += self.cfg.time_layers.past.level_db
                if kit:
                    last_clip[scene.id] = clip
                if prev is not None and interaction is not None:
                    tl.placements.append(Placement(
                        line_id=item.id, holder_id=prev[0].id, type=interaction.type, planned_s=amount,
                        mode=mode, speech_at=speech_at, holder_end=holder_end, entering_end=origin + take.speech_end))
                cursor = max(cursor, origin + take.speech_end)
                prev = (item, take, origin, clip)
                cue_since_line = False
            scene_end[scene.id] = cursor
        tl.total = max([cursor] + [c.end for c in tl.clips]) + mix.bed_fade_s
        if kits:
            SceneStager(self.cfg).stage(tl, script, kits, scene_start, first_voice, scene_end, last_clip, sounds, walla or {})
            return tl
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


class SceneStager:
    """The sound of every scene made from a card (`SceneKit`): the one library bed under the whole scene from the start (it fades in over the transition's number of seconds before the first voice), a murmur
    under it only where the card has people about, each spot at the line that gives it its reason, the background voices at their offsets, and music only at the places the config allows: the theme before the
    first scene and after the last, the motif of a jump into the past, the sting of a return, a swell after an act and one emotional peak. All are positioned by the real times of the voices."""

    def __init__(self, cfg: AudioDramaConfig):
        self.cfg = cfg
        self.level = lambda layer, lu=None: cfg.sound.gain_db(layer, cfg.loudness.target_lufs, lu)          # noqa: E731
        self.cue = cfg.staging.music.cue_lu
        self.under = cfg.staging.music.under_speech_lu

    def stage(self, tl: Timeline, script: Script, kits: dict[str, SceneKit], start: dict[str, float], first: dict[str, float], end: dict[str, float], last: dict[str, Clip],
              sounds: dict[str, SoundFile], walla: dict[str, Take]) -> None:
        cfg, entry = self.cfg, self.cfg.entry
        scenes = script.scenes
        for index, scene in enumerate(scenes):
            kit = kits[scene.id]
            recipe = cfg.transitions["opening" if index == 0 else kit.transition]
            nxt = kits[scenes[index + 1].id] if index + 1 < len(scenes) else None
            s, e = start[scene.id], end[scene.id]
            tail, fade = (cfg.endings[kit.ending_type].tail_s, cfg.mix.bed_fade_s)
            if nxt is not None:
                after = cfg.transitions[nxt.transition]
                tail, fade = tail + after.tail_s + after.fade_s, after.fade_s
                if after.voice_fade and scene.id in last:
                    last[scene.id].fade_out_s = min(after.fade_s, last[scene.id].length)
            mark = SceneMark(scene_id=scene.id, start=s, first_voice=first.get(scene.id, s), end=e, transition=kit.transition)
            tl.marks[scene.id] = mark
            if kit.bridge:
                self._underscore(tl, kit, mark, sounds, s, e + tail)
                continue
            bed_end = e + tail
            if index == 0:
                self._theme(tl, mark, sounds, entry.theme_open, s, s + entry.theme_s)
            self._bed(tl, kit, scene, mark, sounds, s, bed_end, recipe.bed_fade_in_s, fade)
            self._spots(tl, kit, mark, sounds, s)
            self._walla(tl, kit, scene, mark, walla, s)
            self._music(tl, kit, mark, sounds, recipe, s, e, nxt is not None)
            self._underscore(tl, kit, mark, sounds, s, bed_end)
        final = kits[scenes[-1].id]
        closing = sounds.get(f"motif:{entry.theme_close}")
        if closing is not None and not final.bridge:
            at = end[scenes[-1].id] + cfg.endings[final.ending_type].tail_s
            tl.clips.append(Clip(track="music", kind="music", ref="theme_close", path=closing.path, at=at, offset=0.0, length=closing.duration, gain_db=self.level("music", self.cue)))
            tl.marks[scenes[-1].id].music.append(("theme_close", at, at + closing.duration))
        tl.total = max([tl.total, *(b.end for b in tl.beds), *(c.end for c in tl.clips)]) + cfg.mix.bed_fade_s

    def _bed(self, tl: Timeline, kit: SceneKit, scene: Scene, mark: SceneMark, sounds: dict[str, SoundFile], s: float, end: float, fade_in: float, fade_out: float) -> None:
        bed = sounds.get(f"bed:{kit.location}")
        if bed is None:
            return
        tl.beds.append(Bed(cue_id=f"bed:{scene.id}", path=bed.path, start=s, end=end, gain_db=self.level("bed"), duck_db=self.cfg.sound.duck.db, kind="bed", fade_in_s=fade_in, fade_out_s=fade_out))
        mark.bed_start = s
        murmur = sounds.get(f"murmur:{kit.location}")
        if kit.people_present and murmur is not None:
            tl.beds.append(Bed(cue_id=f"murmur:{scene.id}", path=murmur.path, start=s, end=end, gain_db=self.level("bed") + self.cfg.staging.murmur_offset_db, duck_db=self.cfg.sound.duck.db, kind="bed",
                               fade_in_s=fade_in, fade_out_s=fade_out))
            mark.murmur = True

    def _spots(self, tl: Timeline, kit: SceneKit, mark: SceneMark, sounds: dict[str, SoundFile], s: float) -> None:
        """Each spot of the kit at the line it belongs to: `before` ends as the line's first word begins (it starts `before_s` ahead), `during` starts with it, `after` starts when the line ends."""
        rules = self.cfg.staging.spots
        for number, cue in enumerate(kit.spots, 1):
            file = sounds.get(cue.key or f"spot:{kit.location}:{cue.spot}")
            if file is None:
                continue
            line = tl.voice(cue.line_id)
            speech_at = line.at + self.cfg.mix.lead_pad_s
            length = min(file.duration, self.cfg.sound.spot_seconds)
            at = {"before": speech_at - min(length, rules.before_s), "during": speech_at, "after": line.end}[cue.when]
            at = max(s, at)
            tl.clips.append(Clip(track="sfx", kind="sfx", ref=f"{mark.scene_id}:spot{number}", path=file.path, at=at, offset=0.0, length=length, gain_db=self.level("spot"), fade_out_s=min(rules.fade_out_s, length)))
            mark.spots.append(SpotMark(cue.spot, cue.line_id, cue.when, cue.quote, cue.source, at, length))

    def _walla(self, tl: Timeline, kit: SceneKit, scene: Scene, mark: SceneMark, walla: dict[str, Take], s: float) -> None:
        entry, mix = self.cfg.entry, self.cfg.mix
        space = scene.space or self.cfg.space.default_space
        for number, (line, at) in enumerate(zip(kit.walla, entry.walla_at_s, strict=False)):
            take = walla.get(f"{scene.id}:w{number + 1}")
            if take is None:
                continue
            offset = max(0.0, take.speech_start - mix.lead_pad_s)
            tl.clips.append(Clip(track=line.role, kind="walla", ref=f"{scene.id}:w{number + 1}", path=take.path, at=s + at, offset=offset, length=min(take.duration, take.speech_end + mix.tail_pad_s) - offset,
                                 gain_db=entry.walla_lu, pan=-0.6 if number % 2 else 0.6, perspective=line.perspective, space=space))
            mark.walla.append(s + at)

    def _music(self, tl: Timeline, kit: SceneKit, mark: SceneMark, sounds: dict[str, SoundFile], recipe, s: float, e: float, more: bool) -> None:
        """The music of a scene, only where it is allowed: the motif of a jump into the past (under the first seconds), the sting of a return, a swell in the gap after an act's last scene, and the one emotional peak."""
        entry, staging = self.cfg.entry, self.cfg.staging.music
        underscore = (kit.motif or entry.past_motif_default) if recipe.motif_s else None
        if recipe.motif_s and kit.transition == self.cfg.cards.to_past and underscore in self.cfg.music.motifs and f"motif:{underscore}" in sounds:
            stop = min(e, s + recipe.motif_s)
            tl.beds.append(Bed(cue_id=f"motif:{mark.scene_id}", path=sounds[f"motif:{underscore}"].path, start=s, end=stop, gain_db=self.level("music", self.under), duck_db=self.cfg.sound.duck.db, kind="music",
                               fade_in_s=recipe.motif_fade_in_s, fade_out_s=self.cfg.mix.bed_fade_s))
            mark.music.append((underscore, s, stop))
        if recipe.signature and f"motif:{recipe.signature}" in sounds:
            signature = sounds[f"motif:{recipe.signature}"]
            tl.clips.append(Clip(track="music", kind="music", ref=f"{mark.scene_id}:signature", path=signature.path, at=s, offset=0.0, length=signature.duration, gain_db=self.level("music", self.cue)))
            mark.music.append((recipe.signature, s, s + signature.duration))
        if recipe.sting and "motif:sting" in sounds:
            sting = sounds["motif:sting"]
            tl.clips.append(Clip(track="music", kind="music", ref=f"{mark.scene_id}:sting", path=sting.path, at=s, offset=0.0, length=sting.duration, gain_db=self.level("music", self.cue)))
            mark.music.append(("sting", s, s + sting.duration))
        motif = sounds.get(f"motif:{entry.grief_motif}")
        if motif is None:
            return
        if kit.act_end and more and staging.closing_s:
            tl.beds.append(Bed(cue_id=f"closing:{mark.scene_id}", path=motif.path, start=e, end=e + staging.closing_s, gain_db=self.level("music", self.cue), duck_db=self.cfg.sound.duck.db, kind="music",
                               fade_in_s=staging.closing_fade_in_s, fade_out_s=self.cfg.mix.bed_fade_s))
            mark.music.append((entry.grief_motif, e, e + staging.closing_s))
        if kit.peak_line:
            line = tl.voice(kit.peak_line)
            start = max(s, line.at - staging.peak_lead_s)
            stop = min(line.end + staging.peak_tail_s, start + staging.peak_max_s)
            tl.beds.append(Bed(cue_id=f"peak:{mark.scene_id}", path=motif.path, start=start, end=stop, gain_db=self.level("music", self.under), duck_db=self.cfg.sound.duck.db, kind="music",
                               fade_in_s=staging.peak_fade_s, fade_out_s=staging.peak_fade_s))
            mark.music.append((entry.grief_motif, start, stop))

    def _underscore(self, tl: Timeline, kit: SceneKit, mark: SceneMark, sounds: dict[str, SoundFile], s: float, end: float) -> None:
        """The story's music under a whole scene (narrator-only bridges too): the scene's motif when it is an underscore, else the config's default of the time layer, quiet under the voices, faded in and out; and a
        stinger at the start of a scene whose card function the config lists (a reveal)."""
        staging = self.cfg.staging.music
        if not staging.underscore:
            return
        motifs = self.cfg.music.motifs
        name = kit.motif if kit.motif in motifs and motifs[kit.motif].role == "underscore" else (staging.underscore_past_default if kit.time_layer == "past" else staging.underscore_default)
        if kit.function in staging.sting_functions and f"motif:{staging.sting_motif}" in sounds:
            sting = sounds[f"motif:{staging.sting_motif}"]
            tl.clips.append(Clip(track="music", kind="music", ref=f"{mark.scene_id}:stinger", path=sting.path, at=s, offset=0.0, length=sting.duration, gain_db=self.level("music", self.cue)))
            mark.music.append((staging.sting_motif, s, s + sting.duration))
        if f"motif:{name}" not in sounds:
            return
        end = min(end, s + staging.underscore_max_s)
        tl.beds.append(Bed(cue_id=f"underscore:{mark.scene_id}", path=sounds[f"motif:{name}"].path, start=s, end=end, gain_db=self.level("music", staging.underscore_lu), duck_db=self.cfg.sound.duck.db, kind="music",
                           fade_in_s=staging.underscore_fade_s, fade_out_s=staging.underscore_fade_s))
        mark.music.append((name, s, end))

    def _theme(self, tl: Timeline, mark: SceneMark, sounds: dict[str, SoundFile], motif: str, start: float, stop: float) -> None:
        theme = sounds.get(f"motif:{motif}")
        if theme is None:
            return
        tl.beds.append(Bed(cue_id="theme_open", path=theme.path, start=start, end=min(stop, start + theme.duration), gain_db=self.level("music", self.cue), duck_db=self.cfg.entry.theme_duck_db, kind="music",
                           fade_in_s=1.0, fade_out_s=self.cfg.mix.bed_fade_s))
        mark.music.append((motif, start, stop))
