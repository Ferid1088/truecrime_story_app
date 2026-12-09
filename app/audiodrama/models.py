"""The data of an audio drama: the script (cast, scenes, lines and cues), the plan of who speaks over whom and which sounds belong where, and the takes."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.audiodrama.vocab import InteractionType


@dataclass
class Character:
    key: str                          # the name in the script (the cast table)
    voice_id: str
    voice_name: str = ""
    description: str = ""
    is_narrator: bool = False
    profile: dict[str, float] = field(default_factory=dict)
    pan: float = 0.0
    perspective: str = ""               # where the role stands to the listening point (space.perspectives), when a line does not say
    gender: str = "male"              # of the voice (the pool says): the nonverbal sounds of the person are made in that gender


@dataclass
class Segment:
    """One stretch of a line with its own delivery (the tone changes inside a sentence), or a sound that is no word. A speech segment is voiced alone; its numbers are the delivery's from the config,
    over-written by what the screenplay wrote on the marker."""

    kind: str                          # "speech" | "sound"
    text: str = ""                     # the words (speech)
    delivery: str = ""                 # the delivery's name (speech) or the nonverbal sound's name (sound)
    speed: float | None = None         # time-stretch factor; None = the delivery's
    stability: float | None = None
    style: float | None = None


@dataclass
class Line:
    id: str
    speaker: str
    text: str
    tone: str = ""
    intensity: float | None = None
    # The script marks a line that is cut off by a dash at the end: it is told as an unfinished sentence.
    unfinished: bool = False
    # A speech that goes on after a pause the script wrote inside it: the same speaker, no change of turn.
    continues: bool = False
    # The ElevenLabs audio tag that acts the line's tone ([whispers] ...), set by audiodrama/tags.py; it is sent before the words and is not one of them.
    tag: str = ""
    # The rows (0-based) of the screenplay text that hold the line's words, in order (a speech may be written over several rows); the text of a line is changed through them.
    rows: tuple[int, ...] = ()
    # Where the line's speech stands in the text: the row of its header («role  «tone» [tag] {voice}») and the last row of the whole speech (its pauses included).
    header_row: int = -1
    speech_end: int = -1
    # A voice written on the line's header ({Name}) instead of its role's voice; and whether the tag was written there ([whispers], or [none] for no tag) or comes from the tone.
    voice_id: str = ""
    tag_mode: str = ""          # "" (from the tone) | "set" | "none"
    # What the screenplay wrote with performance markers (<unsure>ام... فکر می‌کنم <sure>مال آدمه.): the words with their markers, and the segments they make. `text` holds only the spoken words
    # (fillers included). A line without markers has no segments: it is voiced as one plain piece.
    marked: str = ""
    segments: list[Segment] = field(default_factory=list)
    # Where the voice stands to the listening point (a name of config audiodrama.space.perspectives), written on the header as «@door»; "" = the default of the role.
    perspective: str = ""

    @property
    def performance_text(self) -> str:
        return self.marked or self.text


@dataclass
class Cue:
    id: str
    kind: str                         # "sfx" | "music" | "silence"
    text: str
    seconds: float | None = None      # a silence's length; the written length of a sound if the script gave one


@dataclass
class Scene:
    id: str
    title: str
    items: list[Line | Cue] = field(default_factory=list)
    # The acoustic space of the scene (a name of config audiodrama.space.spaces), written under the heading as «(space: kitchen)»; "" = the default space.
    space: str = ""


@dataclass
class Script:
    title: str
    characters: dict[str, Character]
    scenes: list[Scene]
    language: str = "fa"

    def lines(self) -> list[Line]:
        return [i for s in self.scenes for i in s.items if isinstance(i, Line)]

    def cues(self) -> list[Cue]:
        return [i for s in self.scenes for i in s.items if isinstance(i, Cue)]

    def insert_cues(self, after_line: str | None, cues: list[Cue]) -> None:
        """Puts cues right after a line (or at the very beginning when `after_line` is None), in the order given."""
        for scene in self.scenes:
            if after_line is None:
                scene.items[0:0] = cues
                return
            for index, item in enumerate(scene.items):
                if isinstance(item, Line) and item.id == after_line:
                    scene.items[index + 1:index + 1] = cues
                    return
        raise KeyError(after_line)

    def line(self, line_id: str) -> Line:
        for line in self.lines():
            if line.id == line_id:
                return line
        raise KeyError(line_id)


@dataclass
class Interaction:
    """How `line_id` comes in after the line before it, and why."""

    line_id: str
    type: InteractionType
    reason: str
    # The word of the line before it at which the second voice reacts (its index, negative from the end), or the words after which it comes in.
    trigger_word: int | None = None
    trigger_text: str | None = None
    # Seconds that replace the traits' result (a repair after a quality check); None = the traits decide.
    amount_s: float | None = None
    # dB the line before it is turned down while this one speaks (a repair after a quality check); None = the kind's setting.
    duck_db: float | None = None


@dataclass
class SoundSpec:
    cue_id: str
    prompt: str                       # what the sound is, in English (the sound model's language)
    seconds: float
    role: str = "event"               # "event" plays once where the cue stands, "bed" runs under the story
    until: str = "scene_end"          # a bed ends at "scene_end", "script_end" or the id of a cue
    gain_db: float = 0.0              # an offset from the standard level of the sound's layer (the file itself is normalised), not an absolute level
    duck_db: float = 0.0              # a bed turned down by this much while someone speaks (0 = not at all)
    kind: str = "sfx"                 # "sfx" or "music"
    variant: int = 0                  # a sound the listener rejected is made again as the next variant (a new file for the same prompt)

    @property
    def layer(self) -> str:
        """Which loudness layer the sound belongs to: music, a bed under the story, or a spot (a sound heard once)."""
        return "music" if self.kind == "music" else ("bed" if self.role == "bed" else "spot")


@dataclass
class DramaPlan:
    interactions: dict[str, Interaction] = field(default_factory=dict)
    sounds: dict[str, SoundSpec] = field(default_factory=dict)
    profiles: dict[str, dict[str, float]] = field(default_factory=dict)
    positions: dict[str, dict[str, float]] = field(default_factory=dict)


def _plain(word: str) -> str:
    """A word without its punctuation (the zero-width joiner of Persian stays)."""
    return "".join(c for c in word if c.isalnum() or c == "\u200c")


@dataclass
class WordTime:
    text: str
    start: float
    end: float


@dataclass
class Take:
    """One voiced line: the audio (mp3) and where each word is in it."""

    line_id: str
    path: str
    words: list[WordTime]
    duration: float
    voice_id: str
    attempt: int = 0
    credits: int = 0                        # what the provider charged for the calls THIS take made (its own `character-cost`; 0 for a take found by its content and not paid again)
    unpriced: bool = False                  # a call of this take was paid but the provider did not say what it charged
    voiced_end: float | None = None         # where the voice is last heard (measured from the audio); the provider's last word time runs past it

    @property
    def speech_start(self) -> float:
        return self.words[0].start if self.words else 0.0

    @property
    def speech_end(self) -> float:
        """The end of the last word: the provider's word time, or where the voice is last heard when that is earlier (the provider's character times run a fraction of a second past the sound)."""
        end = self.words[-1].end if self.words else self.duration
        return min(end, self.voiced_end) if self.voiced_end is not None else end

    def word_index(self, trigger_word: int | None, trigger_text: str | None) -> int | None:
        """The word a trigger names: its index, or the last word of the (last) place where `trigger_text` stands."""
        count = len(self.words)
        if trigger_text:
            wanted = [_plain(w) for w in trigger_text.split() if _plain(w)]
            tokens = [_plain(w.text) for w in self.words]
            for start in range(count - len(wanted), -1, -1):
                if tokens[start:start + len(wanted)] == wanted:
                    return start + len(wanted) - 1
            return None
        if trigger_word is None:
            return None
        index = trigger_word if trigger_word >= 0 else count + trigger_word
        return index if 0 <= index < count else None


@dataclass
class Finding:
    """A fault the checks found. `action` says how it is repaired: only the one line or interaction named is touched."""

    kind: str
    line_id: str | None
    message: str
    action: str = "none"              # "retake" (voice the line again) | "adjust" (place the interaction again) | "none" (for the writer)
    detail: dict = field(default_factory=dict)
