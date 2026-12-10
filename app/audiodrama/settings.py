"""The settings of the audio drama (config/parameters/audiodrama.json). Every number of the timing, the mix and the checks lives there."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.audiodrama.card_settings import (
    CardVocabulary,
    Casting,
    Court,
    DramaLength,
    NarratorLimits,
    Redundancy,
    SceneLimits,
)
from app.audiodrama.grammar_settings import GrammarReviewSettings
from app.audiodrama.kit_settings import (
    EndingSettings,
    EntrySettings,
    StagingSettings,
    TransitionSettings,
)
from app.audiodrama.state_settings import (
    DialogueSettings,
    FilmAdaptationSettings,
    FilmPerspectiveSettings,
    LengthFitSettings,
    PerspectiveSettings,
    ReportSettings,
    StateSettings,
    TimeLayers,
)
from app.audiodrama.vocab import TRAITS, InteractionType

LAYERS = ("bed", "spot", "music")


class Timing(BaseModel):
    """When the second voice comes in. `gap`: seconds of silence after the first voice; `overlap`: seconds both voices are heard together.
    The point inside the range follows the traits of the two characters (`entering` of the one who comes in, `holding` of the one who is talking);
    a trait with a leading "!" counts the other way round (1 minus the number)."""

    mode: Literal["gap", "overlap"]
    min_s: float = Field(ge=0)
    max_s: float = Field(ge=0)
    entering: list[str]
    holding: list[str] = []
    # The overlap is counted back from the end of the first voice ("end") or from the end of the trigger word ("trigger").
    anchor: Literal["end", "trigger"] = "end"
    # How much the first voice is turned down while the second one speaks (dB, 0 = not at all): arguments and shared laughter keep both loud.
    duck_holder_db: float = Field(default=0.0, ge=0)
    # The line that is interrupted must be told as an unfinished sentence (it ends with a dash in the script).
    holder_unfinished: bool = False

    @model_validator(mode="after")
    def _check(self):
        if self.max_s < self.min_s:
            raise ValueError("timing: max_s is smaller than min_s")
        unknown = {t.lstrip("!") for t in self.entering + self.holding} - set(TRAITS)
        if unknown:
            raise ValueError(f"timing names unknown traits {sorted(unknown)}")
        return self


class StagePosition(BaseModel):
    pan: float = Field(ge=-1, le=1)         # -1 left, 0 centre, 1 right
    perspective: str = "mid"                # where the role stands to the listening point when a line does not say (a name of space.perspectives)


class MixSettings(BaseModel):
    sample_rate: int = Field(default=44100, ge=8000)
    mp3_kbps: int = Field(default=192, ge=64)
    # The silence around a take is cut at the first and last word; this much stays (seconds).
    lead_pad_s: float = Field(default=0.03, ge=0)
    tail_pad_s: float = Field(default=0.12, ge=0)
    # A voice cut by hand (the fallback) fades out over this long, so there is no click.
    cut_fade_s: float = Field(default=0.06, gt=0)
    # Beds and sounds fade in and out over this long; a bed that is repeated crossfades over `loop_crossfade_s`.
    bed_fade_s: float = Field(default=2.0, ge=0)
    loop_crossfade_s: float = Field(default=0.5, ge=0)
    # Ducking of music and beds under speech: gain in dB while someone speaks, and the ramps.
    duck_ramp_s: float = Field(default=0.25, gt=0)
    # A sound effect blocks the story at most this long: its tail may ring under the next voice.
    event_block_max_s: float = Field(default=2.5, ge=0)
    # Seconds between two lines of the same speaker (a continued speech) when the script gives no pause.
    continue_gap_s: float = Field(default=0.15, ge=0)
    # The master's true-peak ceiling (dBTP, 4x oversampled; the limiter works against it) and the level of the room tone that runs under the whole mix (dBFS RMS), so that a silence is a room and never digital zero.
    true_peak_db: float = Field(default=-1.5, le=0)
    noise_floor_db: float = Field(default=-55.0, le=-40)
    noise_floor_lowpass_hz: float = Field(default=0.0, ge=0)        # the room tone's top is rolled off above this (0 = not): a room, not a hiss
    export_stems: bool = False
    # Silence between scenes: from `scene_gap_min_s` to `scene_gap_max_s` (the longer, the heavier the last line before it or the nearer a jump in time: a scene that opens with the narrator),
    # and the extra gap after a line of `long_line_words` words or more (a heavy line is held for a beat).
    scene_gap_min_s: float = Field(default=1.2, ge=0)
    scene_gap_max_s: float = Field(default=2.5, ge=0)
    # Silence between scenes is short (owner, 2026-12-08: too long): from the last voice of a scene to the first voice of the next at most `max_scene_gap_s`, and at most `max_marked_scene_gap_s` for a jump in time
    # or after an act (`marked_transitions`), which may pause on purpose. The QA reports a longer one.
    max_scene_gap_s: float = Field(default=1.0, gt=0)
    max_marked_scene_gap_s: float = Field(default=2.5, gt=0)
    min_bed_lead_s: float = Field(default=0.3, ge=0)            # a scene's bed starts at least this long before its first voice, however short the gap is capped
    marked_transitions: list[str] = ["to_past", "to_present", "act_end"]
    long_line_words: int = Field(default=30, ge=1)
    long_line_gap_extra_s: float = Field(default=0.5, ge=0)
    # A take is heard up to the last frame within this many dB of its loudest frame (the provider's last word time runs 0.2 to 0.35 s past the sound, which made every turn sound slower than planned).
    voiced_end_floor_db: float = Field(default=-30.0, le=0)


class Checks(BaseModel):
    """The engineering checks after the mix (qa.py)."""

    max_planned_deviation_s: float = Field(default=0.12, ge=0)       # an overlap or gap this far from the plan is a finding
    max_unplanned_gap_s: float = Field(default=2.5, gt=0)           # speech gaps longer than this that no pause cue asked for
    min_priority_db: float = Field(default=3.0, ge=0)               # the voice that comes in must be this much louder in an interruption
    hiss_low_hz: float = Field(default=4000.0, gt=0)             # the band in which hiss lives (the noise report and the hiss check)
    hiss_high_hz: float = Field(default=16000.0, gt=0)
    hiss_active_db: float = Field(default=-90.0, le=0)           # blocks quieter than this are silence of a layer, not its level
    max_pause_hf_dbfs: float = Field(default=-55.0, le=0)         # the finished master in a pause (no voice) holds at most this much in the hiss band: more is audible as tape hiss
    buried_below_db: float = Field(default=-18.0, le=0)             # a voice this far under the other in an overlap is not understood
    max_clear_overlap_s: float = Field(default=1.2, gt=0)           # overlaps longer than this need a clear level difference
    clip_peak: float = Field(default=1.0, gt=0)
    max_limited_share: float = Field(default=0.001, ge=0, le=1)
    max_same_type_run: int = Field(default=2, ge=1)                  # the same kind of interaction this many times in a row sounds mechanical
    max_interaction_share: float = Field(default=0.6, gt=0, le=1)    # at most this share of the turns may be anything but a normal turn
    min_seconds_per_word: float = Field(default=0.12, gt=0)         # a take faster than this lost words
    max_seconds_per_word: float = Field(default=1.2, gt=0)          # a take slower than this stumbles or drags
    min_word_share: float = Field(default=0.8, gt=0, le=1)          # the share of the line's words the voice's alignment must find
    max_fix_rounds: int = Field(default=2, ge=0, le=5)
    max_digital_zero_s: float = Field(default=0.2, gt=0)            # a stretch of the master that is digital zero for longer than this sounds like a dropout
    digital_zero_db: float = Field(default=-90.0, le=-60)           # "digital zero" means below this level (dBFS)
    min_interruptions_per_100_lines: float = Field(default=5, ge=0)   # a drama with fewer planned interruptions per 100 lines is reported


class Disclaimer(BaseModel):
    tone: str
    text: str


class SpokenForm(BaseModel):
    from_: str = Field(alias="from")
    to: str


class CastVoice(BaseModel):
    """A voice of a language's cast pool (config audiodrama.voices_by_language): a voice labelled for the drama's own language. The pool's order is the owner's order, best first: the most speaking
    roles get the first voices of their gender."""

    name: str
    id: str = Field(min_length=20, max_length=20)
    gender: str
    age: str
    character: str
    label_source: str
    tone: str = "neutral"           # "subdued" (quiet, tired, no brightness: fit for a grieving relative), "neutral" (calm, even: officers, examiners) or "bright" (warm, friendly, lively), as a listening test of the voice in a quiet delivery found it


class ToneTag(BaseModel):
    tag: str
    words: list[str]


class AudioTags(BaseModel):
    """ElevenLabs v4 audio tags for the drama only: the tone «...» of a line maps to a tag (the first rule whose words stand in the tone), at most `max_share` of the lines get one."""

    enabled: bool
    max_share: float = Field(ge=0, le=1)
    tags: dict[str, str]
    tones: list[ToneTag]

    @model_validator(mode="after")
    def _known(self):
        unknown = {t.tag for t in self.tones} - set(self.tags)
        if unknown:
            raise ValueError(f"audio_tags.tones name tags that are not in the whitelist: {sorted(unknown)}")
        return self


class PunctuationRules(BaseModel):
    """The punctuation the writer is told: the Arabic-script languages (`arabic_script_languages`) use `terminal`, the Arabic comma and question mark; every other language the Latin marks (`latin_*`). A prompt that
    names the Arabic comma to an English writer makes the text hold it (it reached the voice and the subtitles)."""

    terminal: str
    comma: str
    question: str
    latin_terminal: str
    latin_comma: str
    latin_question: str
    arabic_script_languages: list[str]
    max_words_without_comma: int = Field(ge=4)
    max_lines_without_terminal: int = Field(ge=0)


class LoudnessSettings(BaseModel):
    """Every voice sits at one perceived level: each take gets the gain that brings its integrated loudness (LUFS, EBU R128) to `target_lufs`, never so much that its true peak passes
    `true_peak_db`. A role may be trimmed (config), and an acted line keeps its intended place by a small offset per audio tag, applied after the normalisation."""

    target_lufs: float = Field(le=0)
    max_deviation_lu: float = Field(gt=0)             # a take further from the target than this is reported (before the gain, and after it when the peak ceiling stopped it)
    true_peak_db: float = Field(le=0)
    role_trim_db: dict[str, float] = {}
    tone_offsets_db: dict[str, float] = {}
    # The master step: after the sum of all layers the whole master gets one gain that brings its integrated loudness to `target_lufs` (the takes' look is not touched), at most `master_gain_max_db`
    # either way and only when it is further than `master_tolerance_lu` from the target; the limiter then keeps the true peak under the ceiling.
    master_gain_max_db: float = Field(default=3.0, ge=0)
    master_tolerance_lu: float = Field(default=0.2, ge=0)


class NarratorStyle(BaseModel):
    """The narrator is a storyteller talking to a friend: plain spoken language, a hint more careful than the characters. What makes a narrator line sound written: bookish words (per language), the written
    object mark «را» (a spoken «رو» is right), and long sentences."""

    bookish_markers: dict[str, list[str]]
    max_markers_per_100_words: float = Field(ge=0)
    max_formal_ra: int = Field(ge=0)
    max_average_sentence_words: float = Field(gt=0)
    written_words: dict[str, list[str]] = {}         # words of the written language that a spoken bridge never uses (per language), for example a formal object mark


class Delivery(BaseModel):
    """How a stretch of speech is acted (config audiodrama.performance.deliveries). `speed` is a factor applied to the voiced segment by time-stretching (measured: eleven_v4 ignores the speed
    setting of the request), `stability` and `style` go to the voice with the segment, `tag` is a key of audio_tags.tags, `gap_before_s` the silence before the segment when it follows another one."""

    speed: float = Field(gt=0)
    stability: float = Field(ge=0, le=1)
    style: float = Field(ge=0, le=1)
    tag: str = ""
    gap_before_s: float = Field(ge=0)
    level_db: float = 0.0
    description: str


class NonverbalSound(BaseModel):
    """A sound that is no word (laugh, sigh, breath, grunt ...), the same in every language: made by the sound model from a prompt per gender, kept and placed between or into the speech."""

    prompt: dict[str, str]
    seconds: float = Field(gt=0, le=22)
    gain_db: float
    overlap_s: float = Field(ge=0)         # how far the sound runs into the speech that follows it
    trim_s: float = Field(gt=0)            # the sound is cut after this long (the generated clip has silence after the event)

    @model_validator(mode="after")
    def _genders(self):
        if set(self.prompt) != {"male", "female"}:
            raise ValueError("a nonverbal sound needs a prompt for male and for female")
        return self


class Filler(BaseModel):
    text: str
    kind: str


class FillerRate(BaseModel):
    """Fillers per 100 words a character is expected to use: base + per_hesitation x hesitation_behavior, and more in unsure speech; a line count within `tolerance` x the expectation is fine."""

    base_per_100_words: float = Field(ge=0)
    per_hesitation: float = Field(ge=0)
    unsure_bonus_per_100_words: float = Field(ge=0)
    tolerance: float = Field(gt=0)
    min_checked_per_100_words: float = Field(ge=0)       # a person whose target is under this (a blunt or professional speaker) is not asked for fillers: such people speak almost clean; only too many are reported


class PerformanceChecks(BaseModel):
    min_speed_spread: float = Field(ge=0)               # the standard deviation of the speeds of all segments must be at least this (a monotone reading is a finding)
    min_role_speed_difference: float = Field(ge=0)      # the fastest and the slowest speaking role differ at least this much in mean speed
    max_same_perspective_share: float = Field(gt=0, le=1)
    min_nonverbal_per_100_lines: float = Field(ge=0)
    min_segment_lines_share: float = Field(ge=0, le=1)  # at least this share of the lines changes its delivery inside the sentence
    unsure_tone_words: list[str]
    colour_markers: list[str]                          # parts of the variety findings (distances, delivery runs, repeated tag sets, few deliveries) that, still open after the model's retries, are recorded and not fatal
    grief_share_no_filler: float = Field(ge=0, le=1)     # a role whose lines are mostly (more than this share) in a grief delivery is not asked for fillers


class PerformanceSettings(BaseModel):
    # The pace of a language (owner, 2026-12-08: Persian 0.2 faster): every take of the language is played this many times as fast by our own time stretch (pitch kept), on top of its delivery's speed; 1.0 = as the
    # voice speaks. `speed_floor`: a delivery or marker that would only slow a segment down (speed under 1) plays at this speed instead (ElevenLabs does not change its pace with a setting, the slow-down was only
    # our own stretch); `speed_cap` is the most any segment is played faster in all (intelligibility).
    language_tempo: dict[str, float] = {}
    speed_floor: float = Field(default=1.0, gt=0)
    speed_cap: float = Field(default=1.45, gt=0)
    speed_min: float = Field(gt=0)
    speed_max: float = Field(gt=0)
    stability_min: float = Field(ge=0, le=1)
    stability_max: float = Field(ge=0, le=1)
    style_min: float = Field(ge=0, le=1)
    style_max: float = Field(ge=0, le=1)
    segment_gap_default_s: float = Field(ge=0)
    segment_crossfade_s: float = Field(ge=0)
    segment_lead_pad_s: float = Field(ge=0)
    segment_tail_pad_s: float = Field(ge=0)
    max_segments_per_line: int = Field(ge=1)
    default_delivery: str
    deliveries: dict[str, Delivery]
    nonverbal: dict[str, NonverbalSound]
    fillers: dict[str, list[Filler]]
    filler_rate: FillerRate
    checks: PerformanceChecks

    @model_validator(mode="after")
    def _known(self):
        if self.default_delivery not in self.deliveries:
            raise ValueError("performance.default_delivery is not in deliveries")
        if set(self.deliveries) & set(self.nonverbal):
            raise ValueError("a name is both a delivery and a nonverbal sound")
        for name, delivery in self.deliveries.items():
            if not self.speed_min <= delivery.speed <= self.speed_max:
                raise ValueError(f"delivery {name}: speed {delivery.speed} outside {self.speed_min}..{self.speed_max}")
        return self


class Space(BaseModel):
    """An acoustic space: the reverb time, the early reflections, the damping of the highs and the reverb level (dB under the dry voice at 1 m), and the room tone."""

    rt60_s: float = Field(ge=0)
    early_ms: float = Field(ge=0)
    early_gain_db: float
    damping_hz: float = Field(gt=0)
    reverb_db: float
    bed_prompt: str


class Perspective(BaseModel):
    """Where a voice stands to the listening point and what is between: its distance (the pre-delay of the room reverb comes from it), the level, the filters (the highs go with distance and
    occlusion), the proximity boost of the lows for a very close voice, whether the scene's room is heard on it (`send`, moved by `send_scale_db`), and for a phone or radio the drive and the noise."""

    description: str
    distance_m: float = Field(ge=0)
    level_db: float
    highpass_hz: float = Field(gt=0)
    lowpass_hz: float = Field(gt=0)
    proximity_db: float
    send: bool
    send_scale_db: float = 0.0
    predelay: bool
    drive: float = Field(default=0.0, ge=0, le=1)
    noise_db: float | None = None


class SpaceChecks(BaseModel):
    min_centroid_gap_hz: float = Field(ge=0)
    min_level_gap_db: float = Field(ge=0)


class SpaceSettings(BaseModel):
    default_space: str
    default_perspective: str
    narrator_perspective: str
    sample_rate_ir: int = Field(ge=8000)
    ir_seconds_max: float = Field(gt=0)
    spaces: dict[str, Space]
    perspectives: dict[str, Perspective]
    speed_of_sound_m_s: float = Field(gt=0)
    checks: SpaceChecks

    @model_validator(mode="after")
    def _known(self):
        if self.default_space not in self.spaces:
            raise ValueError("space.default_space is not a space")
        if self.default_perspective not in self.perspectives or self.narrator_perspective not in self.perspectives:
            raise ValueError("space.default_perspective / narrator_perspective are not perspectives")
        return self


class Duck(BaseModel):
    """A bed turned down by `db` under speech: it starts to fall `attack_s` before the voice and comes back over `release_s` after it."""

    db: float = Field(ge=0)
    attack_s: float = Field(gt=0)
    release_s: float = Field(gt=0)


class Calibration(BaseModel):
    """The per-voice check of the audio tags: one neutral sentence per language is voiced plain and with each tag by each voice of a cast, and the pitch, level, pace and a recogniser's transcript are compared (a tag
    word that the recogniser hears in the transcript is a leak: the voice spoke the tag)."""

    sentences: dict[str, str]
    tags: list[str]
    leak_words: list[str]
    f0_min_hz: float = Field(gt=0)
    f0_max_hz: float = Field(gt=0)


class Motif(BaseModel):
    """A piece of the drama's music, made once for every case and language by the sound model and reused as it is (never regenerated per case): same descriptors in every prompt, only the instrument differs."""

    prompt: str
    seconds: float = Field(gt=0, le=22)
    loop: bool = False
    role: str            # what it is for: theme, underscore, sting


class MusicSettings(BaseModel):
    motifs: dict[str, Motif]
    cues_per_5_min_min: float = Field(ge=0)
    cues_per_5_min_max: float = Field(ge=0)


class Location(BaseModel):
    """A place the drama can be in, made audible once for every case and language: the acoustic `space` of the mix, a bed under the scene, the spots (sounds heard once) a scene may use by name and, where a crowd
    belongs, a murmur under the background voices. All prompts are for the sound model, in English."""

    space: str
    bed_prompt: str
    spots: dict[str, str]
    murmur_prompt: str = ""


class ListenerSettings(BaseModel):
    """The listener model's check of a library sound: it names what it hears and the sound is kept only if that is what was meant (a spot: one identifiable sound; a bed: an even ambience with no distinct
    event; a murmur: no intelligible words), with no speech-like babble and no music. A rejected sound is made again up to `max_attempts` times in all, then dropped."""

    max_attempts: int = Field(ge=1)


class SoundSettings(BaseModel):
    """The sound the drama's beds, spots and music come from. Every file is brought to the loudness of its layer (`reference_lufs`, measured by EBU R128) before it is staged; the mix then places the layer
    at `levels_lu` under the voice (LU, relative to the voice's own target loudness), so the level never depends on what the sound model happened to make."""

    model: str
    room_tone_seconds: float = Field(gt=0, le=22)
    reference_lufs: dict[str, float]
    levels_lu: dict[str, float]
    duck: Duck
    peak_ceiling_db: float = Field(le=0)         # a normalised file never peaks above this (dBFS)
    locations: dict[str, Location] = {}
    spot_seconds: float = Field(default=4.0, gt=0, le=22)
    bed_lowpass_hz: float = Field(default=0.0, ge=0)           # a bed's top is rolled off above this (0 = not) when it is mixed: wind and room noise read as tape hiss
    spot_lowpass_hz: float = Field(default=0.0, ge=0)          # a spot's top is rolled off above this (0 = not): breath, sniffing and rustle sounds are broadband noise that reads as hiss in a pause
    forbidden_bed_words: list[str] = []                         # words no bed or music prompt may hold (a prompt that asks for tape or cassette sound makes it)
    listener: ListenerSettings

    @model_validator(mode="after")
    def _layers(self):
        if set(self.reference_lufs) != set(LAYERS) or set(self.levels_lu) != set(LAYERS):
            raise ValueError(f"sound.reference_lufs and sound.levels_lu need exactly the layers {list(LAYERS)}")
        return self

    def gain_db(self, layer: str, voice_lufs: float, level_lu: float | None = None) -> float:
        """The gain that puts a file normalised to its layer's reference at `levels_lu` (or `level_lu`) under a voice of `voice_lufs`."""
        return voice_lufs + (self.levels_lu[layer] if level_lu is None else level_lu) - self.reference_lufs[layer]


class Dereverb(BaseModel):
    """Weighted prediction error (WPE) dereverberation of one channel: the late reverberation of a take is predicted from `taps` earlier frames, `delay` frames back, and taken away."""

    enabled: bool
    delay: int = Field(ge=1)
    taps: int = Field(ge=1)
    iterations: int = Field(ge=1)
    fft: int = Field(ge=64)
    hop: int = Field(ge=16)
    protect_fade_ms: float = Field(ge=0)         # a sound from the sound model inside a take is given back unchanged, with this fade at its edges

    @model_validator(mode="after")
    def _frame(self):
        if self.hop > self.fft or self.fft % self.hop:
            raise ValueError("matching.dereverb: hop must divide fft")
        return self


class Expander(BaseModel):
    """The take's own pause floor taken out: frames more than `threshold_db_under_peak` under the take's `peak_percentile` level are turned down (`slope`:1 below the threshold, at most `max_depth_db`),
    the gain smoothed over `smooth_ms`."""

    enabled: bool
    envelope_ms: float = Field(gt=0)
    peak_percentile: float = Field(gt=0, le=100)
    threshold_db_under_peak: float = Field(gt=0)
    slope: float = Field(gt=1)
    max_depth_db: float = Field(gt=0)
    smooth_ms: float = Field(ge=0)


class Tone(BaseModel):
    """The tonal balance of every voice pulled toward the cast's mean. Band levels (dB, relative to the `reference_band`) are measured once per voice over its takes; the correction per band is clamped to
    +-`max_correction_db`, weighted by 1 - keep_character (a voice may keep more of its own character), and applied to every take of the voice as one smooth zero-phase curve, with a high-pass."""

    enabled: bool
    bands_hz: list[float]
    reference_band: int = Field(ge=0)
    max_correction_db: float = Field(ge=0)
    highpass_hz: float = Field(gt=0)
    highpass_order: int = Field(ge=1)
    keep_character: float = Field(ge=0, le=1)
    keep_character_by_voice: dict[str, float] = {}
    narrator_keep_character: float = Field(ge=0, le=1)       # the narrator stays outside the scene: he is matched, but keeps more of himself and is not part of the cast's mean
    profile_min_seconds: float = Field(gt=0)             # takes shorter than this do not count for a voice's band levels (they are corrected with the voice's curve all the same)
    fft: int = Field(ge=256)

    @model_validator(mode="after")
    def _bands(self):
        if len(self.bands_hz) < 3 or self.bands_hz != sorted(self.bands_hz) or self.bands_hz[0] != 0 or not 0 <= self.reference_band < len(self.bands_hz) - 1:
            raise ValueError("matching.tone: bands_hz must rise from 0 and reference_band must name one of the bands")
        if any(not 0 <= v <= 1 for v in self.keep_character_by_voice.values()):
            raise ValueError("matching.tone.keep_character_by_voice: numbers outside 0..1")
        return self


class MatchStage(BaseModel):
    enabled: bool


class MatchChecks(BaseModel):
    """What "the voices of a scene share one space" means in numbers (standard deviation over the voices of a scene, on the matched takes)."""

    max_loudness_sd_lu: float = Field(gt=0)
    max_floor_sd_db: float = Field(gt=0)             # the level of the pauses, under the take's peak, with the room tone every voice shares added
    max_band_sd_db: float = Field(gt=0)
    max_edge_band_sd_db: float = Field(gt=0)         # the lowest and the highest band are limited by the clamp and by what the source holds
    gap_below_peak_db: float = Field(gt=0)           # a frame this far under the take's peak is a pause
    max_zero_share: float = Field(ge=0, le=1)        # the share of a voice's frames that are exact digital zero, after the shared room tone is added
    max_asr_loss_worsening: float = Field(ge=0, le=1)   # the speech recogniser may lose at most this share of words more after the matching than before (measured live)


class MatchingSettings(BaseModel):
    enabled: bool
    dereverb: Dereverb
    expander: Expander
    tone: Tone
    loudness: MatchStage
    checks: MatchChecks


class AudioDramaConfig(BaseModel):
    model_id: str = "eleven_v4"
    voice_settings: dict[str, float] = {"stability": 0.45, "similarity_boost": 0.8}
    seed: int = 0
    work_dir: str = "data/audiodrama"
    default_intensity: float = Field(default=0.5, ge=0, le=1)
    # How much the line's emotional intensity moves the point in the timing range (0 = not at all).
    intensity_weight: float = Field(default=0.3, ge=0, le=1)
    # How much of the holder's traits counts against the entering character's.
    holder_weight: float = Field(default=0.3, ge=0, le=1)
    # The offset of the point inside the range that no trait explains, as a share of the range, from a seeded hash of the line.
    jitter_share: float = Field(default=0.1, ge=0, le=1)
    default_profile: dict[str, float] = {}
    narrator_names: list[str] = []
    # The narrator's voice in a drama (owner decision of 2026-12-06: Bill); None = the app's voice of the language. A drama may name its own.
    narrator_voice_id: str | None = None
    # The known voices by name, for scripts that name a voice only ("Erzaehler (Bill):"); the ElevenLabs key cannot list voices.
    voices: dict[str, str] = {}
    # A line that starts with one of these ends the script ("پایانِ بخش اول").
    end_markers: list[str] = []
    # Spoken numbers of a pause cue ("دو ثانیه"): word -> seconds; "half" words add 0.5.
    silence_words: dict[str, float] = {}
    silence_half_words: list[str] = ["نیم"]
    positions: list[StagePosition] = [StagePosition(pan=0.0)]
    timings: dict[str, Timing]
    mix: MixSettings = Field(default_factory=MixSettings)
    checks: Checks = Field(default_factory=Checks)
    prompt_influence: float = Field(default=0.5, ge=0, le=1)
    director_retries: int = Field(default=1, ge=0, le=3)
    # The words a minute of a drama (the writer's length for an act) and how much of the screenplay so far the writer sees for the next act.
    spoken_words_per_minute: int = Field(ge=60, le=300)
    so_far_chars: int = Field(ge=500)
    # A drama is not a narration: the narrator's share of the spoken words (checked for every act), the number of voices besides the narrator that must speak, and how often an act
    # that fails a check is asked for again before the run stops.
    narrator_share_max: float = Field(gt=0, lt=1)
    min_speaking_roles: int = Field(ge=1)
    max_role_share: float = Field(gt=0, lt=1)
    min_act_words_share: float = Field(ge=0, le=1)
    act_retries: int = Field(ge=0, le=4)
    # The languages whose drama voices the owner reviews in the app (Farsi review > Audio drama voices).
    review_languages: list[str] = []
    # The cast pool per language (besides the narrator): only voices of the drama's own language, in the owner's order. A language with an empty pool has no drama yet (its voices are added
    # when the language is done).
    voices_by_language: dict[str, list[CastVoice]]
    audio_tags: AudioTags
    performance: PerformanceSettings
    space: SpaceSettings
    sound: SoundSettings
    matching: MatchingSettings
    drama: DramaLength
    scenes: SceneLimits
    narrator_limits: NarratorLimits
    redundancy: Redundancy
    casting: Casting
    court: Court
    cards: CardVocabulary
    music: MusicSettings
    transitions: dict[str, TransitionSettings]
    endings: dict[str, EndingSettings]
    entry: EntrySettings
    staging: StagingSettings
    states: StateSettings
    time_layers: TimeLayers
    fillers_by_class: dict[str, float]
    dialogue: DialogueSettings
    perspective: PerspectiveSettings
    film_perspective: FilmPerspectiveSettings
    film_adaptation: FilmAdaptationSettings
    length_fit: LengthFitSettings
    grammar_review: GrammarReviewSettings
    calibration: Calibration
    report: ReportSettings
    loudness: LoudnessSettings
    narrator_style: NarratorStyle
    punctuation: PunctuationRules
    # Cut-off lines (ending with a dash, the next voice cutting in) the writer must write: per 100 lines of an act with at least `cutoff_check_min_lines` lines.
    min_cutoffs_per_100_lines: float = Field(ge=0)          # the whole drama
    min_cutoffs_per_act_per_100_lines: float = Field(ge=0)   # one act (a courtroom or a report act has fewer than a questioning)
    cutoff_check_min_lines: int = Field(ge=1)
    # The first narrator line of every drama (its tone and sentence per language): the program inserts it, the writer does not write it.
    disclaimer: dict[str, Disclaimer]
    # Spoken forms the program puts in the lines of the characters (not the narrator's) after the review, per language.
    character_forms: dict[str, list[SpokenForm]] = {}

    @field_validator("voices_by_language")
    @classmethod
    def _pools(cls, value):
        for language, pool in value.items():
            if len({v.id for v in pool}) != len(pool) or len({v.name for v in pool}) != len(pool):
                raise ValueError(f"audiodrama.voices_by_language.{language} must hold voices with unique ids and names")
        return value

    @field_validator("default_profile")
    @classmethod
    def _profile(cls, value):
        unknown = set(value) - set(TRAITS)
        if unknown or any(not 0 <= v <= 1 for v in value.values()):
            raise ValueError(f"default_profile: unknown traits {sorted(unknown)} or numbers outside 0..1")
        return value

    @model_validator(mode="after")
    def _stage(self):
        unknown = {p.perspective for p in self.positions} - set(self.space.perspectives)
        if unknown:
            raise ValueError(f"positions name perspectives that are not in space.perspectives: {sorted(unknown)}")
        return self

    @model_validator(mode="after")
    def _kits(self):
        if set(self.cards.transition_types) != set(self.transitions) or set(self.cards.ending_types) != set(self.endings):
            raise ValueError("cards.transition_types / cards.ending_types and the keys of transitions / endings must be the same")
        motifs = {self.entry.grief_motif, self.entry.past_motif_default, self.entry.theme_open, self.entry.theme_close}
        if not motifs <= set(self.music.motifs):
            raise ValueError(f"entry names motifs that are not in music.motifs: {sorted(motifs - set(self.music.motifs))}")
        return self

    @model_validator(mode="after")
    def _locations(self):
        unknown = {name: loc.space for name, loc in self.sound.locations.items() if loc.space not in self.space.spaces}
        if unknown:
            raise ValueError(f"sound.locations name spaces that are not in space.spaces: {unknown}")
        return self

    @model_validator(mode="after")
    def _delivery_tags(self):
        unknown = {d.tag for d in self.performance.deliveries.values() if d.tag} - set(self.audio_tags.tags)
        if unknown:
            raise ValueError(f"performance.deliveries name tags that are not in audio_tags.tags: {sorted(unknown)}")
        return self

    @model_validator(mode="after")
    def _all_types(self):
        missing = {t.value for t in InteractionType} - set(self.timings)
        extra = set(self.timings) - {t.value for t in InteractionType}
        if missing or extra:
            raise ValueError(f"audiodrama.timings: missing {sorted(missing)}, unknown {sorted(extra)}")
        return self

    def pool(self, language: str) -> list[CastVoice]:
        """The cast voices of a language, best first (empty: the language has no drama voices yet)."""
        return self.voices_by_language.get(language, [])

    def profile_of(self, overrides: dict[str, float] | None = None) -> dict[str, float]:
        base = {t: self.default_profile.get(t, 0.5) for t in TRAITS}
        base.update({k: min(1.0, max(0.0, float(v))) for k, v in (overrides or {}).items() if k in base})
        return base
