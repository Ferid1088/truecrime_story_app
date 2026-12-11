"""The settings of the feeling chain and of the written dialogue (config/parameters/audiodrama.json: states, time_layers, fillers_by_class, dialogue)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class CardValue(BaseModel):
    """What a state of a scene card (the ladder's words) means in numbers of the line chain: tears, arousal, valence (grief comes from the person's class)."""

    T: float = Field(ge=0, le=1)
    A: float = Field(ge=0, le=1)
    V: float = Field(ge=-1, le=1)


class Steps(BaseModel):
    """How far one line may move a person's feeling: grief only at a trigger, arousal and valence by at most `dA`/`dV`, tears up by `dT_up` (`dT_up_triggered` where the card names a trigger), down by `dT_down`.
    Crying (`cry_T`) needs `ramp_lines` earlier lines of rising tears (from `ramp_min_T`) unless a trigger stands in the card; after it `residue_lines` lines keep tears of `residue_min_T`. A peak
    (tears `peak_T` or arousal `peak_A`) is at most one per `peak_min_gap_s`; a grief or crying delivery is not followed by a light one within `flip_lines` lines."""

    dG: float = Field(gt=0)
    dA: float = Field(gt=0)
    dV: float = Field(gt=0)
    dT_up: float = Field(gt=0)
    dT_up_triggered: float = Field(gt=0)
    dT_down: float = Field(gt=0)
    ramp_lines: int = Field(ge=0)
    ramp_min_T: float = Field(ge=0)
    cry_T: float = Field(gt=0)
    residue_lines: int = Field(ge=0)
    residue_min_T: float = Field(ge=0)
    peak_T: float = Field(gt=0)
    peak_A: float = Field(gt=0)
    peak_min_gap_s: float = Field(ge=0)
    flip_lines: int = Field(ge=1)


class ForbiddenWhenGrief(BaseModel):
    threshold: float = Field(ge=0, le=1)
    markers: list[str]


class StateClass(BaseModel):
    """The first rule whose `when` holds names the delivery a state is acted with (`T_min`, `G_min`, `A_min`, `V_min` are lower, `G_max` an upper bound): the delivery carries speed, tag, level and gap from the config."""

    name: str
    when: dict[str, float]
    delivery: str


class Variety(BaseModel):
    """A feeling has an arc and more than one colour (text quality v3): in a scene a person does not cry in the first `early_lines` lines (tears at most `early_max_T`) unless the card's entry state is crying; no more than
    `max_same_delivery_run` lines in a row carry the same delivery; the same set of inner markers is not used in two lines in a row; a person with `arc_min_lines` lines or more in a scene shows at least
    `arc_min_classes` different deliveries; the filler floor and the people it is not asked of (grief classes) are in `fillers`."""

    early_lines: int = Field(ge=0)
    early_max_T: float = Field(ge=0, le=1)
    max_same_delivery_run: int = Field(ge=1)
    arc_min_lines: int = Field(ge=1)
    arc_min_classes: int = Field(ge=1)
    heavy_classes: list[str]
    no_filler_grief_classes: list[str]
    max_same_inner_share: float = Field(default=0.6, gt=0, le=1)       # no more than this share of one person's lines (from `arc_min_lines` lines) carries the same set of inner markers


class Shock(BaseModel):
    """First contact with something shocking (a body, remains, violence, a death notice): the line the model labels event "shock" leaves the person with arousal of at least `min_A` and valence of at most `max_V`
    (a human reaction first), arousal may rise by `dA` in that one line, and within `mask_lines` lines the professional mask returns: arousal falls by at least `min_recovery` from the shock line (by `dA` steps)."""

    min_A: float = Field(ge=0, le=1)
    max_V: float = Field(ge=-1, le=1)
    dA: float = Field(gt=0)
    mask_lines: int = Field(ge=1)
    min_recovery: float = Field(ge=0)


class StateSettings(BaseModel):
    shock: Shock
    variety: Variety
    grief_floor: dict[str, float]
    card_values: dict[str, CardValue]
    steps: Steps
    forbidden_when_grief: ForbiddenWhenGrief
    flip_light: list[str]
    tempo_step_warn: float = Field(gt=0)
    tempo_step_fail: float = Field(gt=0)
    tempo_sd_min: float = Field(ge=0)
    grief_share_min: float = Field(gt=0, le=1)
    grief_share_G: float = Field(ge=0, le=1)
    classes: list[StateClass]


class PastLayer(BaseModel):
    """People in the past are more relaxed (nobody has died yet): a little quicker, a little louder, a little lighter."""

    tempo_delta: float
    level_db: float
    valence: float
    arousal: float


class TimeLayers(BaseModel):
    past: PastLayer
    past_tempo_check_min_delta: float = Field(ge=0)


class TitleForm(BaseModel):
    """Forms of address for a function (a judge): the forms that fit a man and those that fit a woman. A form for the other gender in a scene with that role is an error."""

    function: str
    male: list[str]
    female: list[str]


class DateWords(BaseModel):
    """The words that make a spoken line a recited date: a month name (people say this morning, last Tuesday, two days ago)."""

    months: list[str]


class CraftSettings(BaseModel):
    """The craft rules of the spoken text (text quality v3): what a character may not say (a source, a recited date, a self-introduction), how long a turn may be, how many questions, how many address forms,
    how much a phrase may repeat, the least cut-offs and fillers of a scene, and the plan's own limits (questioning, cast breadth). Word lists are per language; a language without a list is not checked by that rule."""

    source_citing: dict[str, list[str]]
    self_introduction: dict[str, list[str]]
    date_recital: dict[str, DateWords]
    generic_address: dict[str, list[str]]
    number_words: dict[str, list[str]]
    max_numbers_per_line: int = Field(ge=1)
    transplant_ngram_words: int = Field(ge=3)
    source_language: str
    max_turn_words: int = Field(ge=10)
    max_question_share: float = Field(gt=0, le=1)
    max_qa_chain: int = Field(ge=1)
    min_lines_for_share: int = Field(ge=1)
    max_vocative_line_share: float = Field(gt=0, le=1)
    vocative_min_lines: int = Field(ge=1)
    repeat_ngram_words: int = Field(ge=2)
    repeat_max_lines: int = Field(ge=1)
    min_cutoffs_per_100_lines: float = Field(ge=0)
    min_lines_for_rates: int = Field(ge=1)
    filler_floor_share: float = Field(ge=0, le=1)
    filler_min_words: int = Field(ge=1)
    filler_min_class_rate: float = Field(ge=0)       # a role whose filler class (fillers_by_class) says fewer fillers per 100 words than this (judge, officer, call taker) is not asked for fillers
    min_action_words: int = Field(ge=1)
    max_questioning_word_share: float = Field(gt=0, le=1)
    min_cast_roles: int = Field(ge=1)
    max_self_introductions: int = Field(ge=0)
    min_cast_roles_hard: int = Field(ge=1)               # below this many speaking roles the cast plan is refused; between it and `min_cast_roles` it is a warning (a story slice or a small-cast story)
    min_scene_voices_words: int = Field(ge=1)
    min_scene_voices: int = Field(ge=1)
    review_repair_rounds: int = Field(ge=0)
    you_pronouns: dict[str, list[str]]             # "you", per language: a pronoun directly before a role word is a person announcing the other's role ("you are the ...")
    announce_window_words: int = Field(ge=1)
    announce_known_classes: list[str]              # grief classes of people who know each other (family, friends): they never tell each other who they are
    max_business_share: float = Field(gt=0, le=1)  # the reviewer's lines that are only about handling objects or space, at most this share of a scene's lines
    hard_information_gain: list[str]               # the reviewer's verdicts on what a scene gives the listener that are a hard finding ("none")
    max_bridge_numbers: int = Field(ge=0)          # number words in a narrator bridge: it is a plain spoken sentence, not a note
    min_turn_words: int = Field(ge=1)              # a played card's want, obstacle and turning point each need this many words: a scene with no turn does not exist
    similar_line_jaccard: float = Field(gt=0, le=1)      # two lines are 'the same thing said again' when their word sets overlap this much
    similar_min_words: int = Field(ge=1)                 # a line shorter than this is not compared (a yes, a name)
    max_similar_lines: int = Field(ge=1)                 # at most this many lines of the drama may say the same thing (a question, an instruction, a fact)
    max_circular_questions: int = Field(ge=1)            # at most this many lines of a scene may ask the same question
    min_bridge_sentences: int = Field(ge=1)              # a narrator-only card of fewer sentences is no scene: its line goes into the card next to it
    time_jump_max_words: int = Field(ge=1)               # the narrator's line at a jump in time is short
    time_jump_words: dict[str, list[str]]                # per language: the relative-time words a jump line must hold ("earlier", "before", "later", "back")
    address_classes: dict[str, list[str]]                # role class -> words of a cast function that put a role in that class (police, ...); any other role is a civilian
    max_word_run: int = Field(ge=1)                      # a word said this many times in a row inside a line is the most a person repeats ('my daughter, my daughter')
    max_word_in_scene: int = Field(ge=1)                 # a word of `repeat_min_letters` letters or more said by one person this many times in a scene at most
    repeat_min_letters: int = Field(ge=2)
    min_turn_diversity: float = Field(gt=0, le=1)        # distinct words over all words of a turn: below this a turn only repeats a feeling word
    diversity_min_words: int = Field(ge=4)
    max_phrase_in_scene: int = Field(ge=1)               # a two-word phrase one person says this many times in a scene at most
    max_opener_share: float = Field(gt=0, le=1)          # the share of one person's lines that may start with the same word
    opener_min_lines: int = Field(ge=2)
    plan_critic_hard_rounds: int = Field(ge=0)           # the owner-proxy critic's hard findings about the plan send the Director back in this many fix rounds; after that they stay in the review as warnings (taste is not endless)
    critic_max_per_round: int = Field(ge=1)              # the owner-proxy critic's hard findings repaired per round: the top ones by question rank, the rest wait for the next round
    critic_stall_rounds: int = Field(ge=1)               # rounds without fewer hard findings after which the repair stops and the open findings are recorded
    critic_question_rank: list[str]                      # the critic's questions, most important first
    native_prompt_patterns: int = Field(ge=0)            # phrase patterns per situation in the writer's prompt
    native_prompt_calques: int = Field(ge=0)             # translationese pairs in the writer's and reviewer's prompt


class DialogueSettings(BaseModel):
    craft: CraftSettings
    max_rounds: int = Field(ge=1)
    min_vocatives_words: int = Field(ge=1)
    min_vocatives: int = Field(ge=0)
    talkative_min_share: float = Field(gt=0, le=1)
    talkative_turn_ratio: float = Field(gt=0)
    talkative_min_cutoffs: int = Field(ge=0)
    fillers_tolerance: float = Field(gt=0)
    max_consecutive_filler_starts: int = Field(ge=1)
    context_lines: int = Field(ge=0)
    anchor_keyword_share: float = Field(gt=0, le=1)
    words_min_share: float = Field(gt=0)
    words_max_share: float = Field(gt=0)
    banned_words: dict[str, list[str]]
    forbidden_procedure: dict[str, list[str]]
    title_forms: dict[str, list[TitleForm]]
    filler_starts: dict[str, list[str]]
    foreign_marks: dict[str, dict[str, str]] = {}        # per language: marks of another script the models sometimes write (the Arabic comma in a Latin-script text) and what they become


class ReportSettings(BaseModel):
    """The ranges the measurement report judges against (LU under the voices; the ducked ranges include the duck of the sound settings)."""

    loudness_tolerance_lu: float = Field(gt=0)
    ambience_ducked_lu: tuple[float, float]
    ambience_unducked_lu: tuple[float, float]
    music_under_speech_max_lu: float = Field(le=0)
    max_spots_per_scene: int = Field(ge=0)
    max_spot_repeats: int = Field(ge=0)
    min_motivated_spot_share: float = Field(ge=0, le=1)
    max_music_share_under_speech: float = Field(ge=0, le=1)


class PerspectiveSettings(BaseModel):
    """The multi-perspective story mode (owner spec of 2026-12-07): a central narrator tells the story and hands over briefly to characters as first-person narrators of what they lived, woven together, not dialogues
    between them. The numbers of its checks (the inspector): the narrator's share of the words, the length of a character's turn, how many character turns follow each other, how often the narrator-character-narrator
    pattern may repeat, how many characters speak in a card, how many questions a character may ask (no Q and A), and the disclosure line that says material is performed."""

    narrator_min_share: float = Field(gt=0, lt=1)
    narrator_max_share: float = Field(gt=0, le=1)
    max_character_turn_words: int = Field(ge=10)
    min_character_turn_words: int = Field(ge=1)
    max_consecutive_character_turns: int = Field(ge=1)
    max_alternation_run: int = Field(ge=2)              # narrator, character, narrator, character ... : at most this many character turns in that strict pattern in a row
    max_voices_per_card: int = Field(ge=1)
    max_character_question_share: float = Field(ge=0, le=1)
    identify_window_lines: int = Field(ge=1)            # the narrator names a character's role or name in the lines just before the first turn (audio-first identification)
    disclosure: dict[str, str]                          # per language: the first spoken line (real case, performed from records)
    circular_ok_questions: int = Field(ge=1)
    narrator_max_turn_words: int = Field(ge=10)         # one narrator speech is at most this long (a long summary is cut into parts with a character between, or shortened)
    min_turns_per_card: int = Field(ge=1)               # a card from `min_turns_words` words has at least this many first-person turns
    min_turns_words: int = Field(ge=1)
    min_two_voices_words: int = Field(ge=1)             # a played card of at least this many words (plan) has two character voices
    open_after_rounds: list[str] = []                   # plan findings of the story mode that become recorded warnings when the Director could not meet them in the fix rounds
    filler_min_words: int = Field(ge=1)                 # a character's first-person turns are short and few: the fillers the traits ask for are checked from this many words of one person (the drama's limit is higher)


class PersonState(BaseModel):
    grief_class: str
    state: str


class GenderCues(BaseModel):
    """The words of a language that give a person's gender in the source: honorifics before a name ("Mrs Justice Smith"), the words that make an honorific a judge's (Justice), and the pronouns."""

    honorifics: dict[str, list[str]]           # gender -> honorifics
    judicial: list[str]
    pronouns: dict[str, list[str]]             # gender -> pronouns
    swap: dict[str, dict[str, str]]            # the gender a person becomes -> the pronoun words of the other gender and what they become (he -> she)


class LabelKind(BaseModel):
    patterns: list[str]                # words of a role title (lower case) that make a person this kind
    label: str                         # the official title shown on screen


class GenderedTitle(BaseModel):
    """One title (a word or a phrase) in its masculine and its feminine form; both equal means the title does not inflect."""

    male: str
    female: str


class Genitive(BaseModel):
    """How a language puts a person's name into the genitive for a relative's label ("Sarahs Mutter", "Lukas' Mutter", "Sarah'ın annesi"): the name as the adaptation wrote it may already carry the ending, and the ending is added once."""

    strip: str = ""                    # an ending the adaptation's written form may already carry (German "Sarahs"): taken off again when what is left is the name itself
    suffix: str = ""                   # the ending added to the name (German "s")
    bare_endings: list[str] = []       # last letters after which the ending is not added (German s, ß, x, z)
    bare_suffix: str = ""              # what such a name gets instead (German apostrophe)
    harmony: dict[str, str] = {}       # last vowel of the name -> its ending (Turkish vowel harmony); used instead of `suffix`
    vowels: str = ""                   # the language's vowels (Turkish): a name that ends on one gets `after_vowel` first
    after_vowel: str = ""              # the buffer letter between a vowel-final name and the ending (Turkish "n")
    joiner: str = ""                   # between the name and a harmony ending (the Turkish apostrophe)


class LabelWords(BaseModel):
    """The title words of one language for the speaker label (the film shows who is speaking, never the narrator): the kinds of person with their official titles in the order they are tried, the words of a relative
    ("Victim's mother" before the victim is named, "<Name>'s mother" after), the plain title of a kind of person with no other title, and how the parts are joined."""

    owner_unknown: str
    possessive: str                    # {owner} {relation}: the relative of a person the story names ({owner} already in the genitive when `genitive` is set)
    genitive: Genitive | None = None   # the language's genitive of a name; none: {owner} is the name itself (the pattern holds the ending or a preposition)
    possessive_unknown: str = ""      # {relation}: the relative of the victim before the story names her (empty: the possessive with `owner_unknown`)
    separator: str                     # between the title and the name: none of a colon or a dash, the title comes first
    descriptor_join: str               # between a title that two people share and the few words that tell them apart
    culprit_word: str
    victim_word: str
    relations: dict[str, list[str]]    # a relation -> the words of a role title that name it
    relation_words: dict[str, str]     # a relation -> its word in this language
    affixed: bool = False               # the language attaches pronouns and case endings to the word (Turkish, Arabic): a title word also matches inside a longer word
    judge_titles: dict[str, str] = {}   # gender -> the form of address of a judge the source names ("Mrs Justice"): shown title first, then the name
    kinds: list[LabelKind]
    skip_words: list[str] = []         # the words that start what is left of a role title and are not part of the descriptor (the, who, that)
    relative_pronouns: list[str] = []  # the relative pronouns that start a descriptor of a role title ("who read the messages", "che ha letto", "qui a lu"): the descriptor keeps one so it stays a complete relative clause
    elisions: list[str] = []           # the elided articles and prepositions of the language (Italian l', dell'; French l', d', qu'): split from the next word when the role title is read, joined again when the label is written
    clause_starts: list[str] = []      # the relative pronouns (who, que, qui, الذي): a descriptor that has to be shortened ends before the first one, so a clause is never cut in the middle
    dangling_words: list[str] = []     # the articles, prepositions, conjunctions, possessives and auxiliaries a descriptor never ends on
    plain: dict[str, str]              # a filler class -> its title when no kind matches
    gendered_titles: list[GenderedTitle] = []          # the masculine and feminine form of every title the label and the role names use: the label of a woman is shown in the feminine form (empty: the language's titles do not inflect)
    leading_articles: dict[str, list[str]] = {}        # gender -> the articles that may start a role title ("der", "die"): a title that starts with the other gender's article is refused
    proclitics: list[str] = []                         # attached prefixes of a title word (the Arabic article) that are no part of the form


class SpeakerLabelSettings(BaseModel):
    """The on-screen label of a person who speaks in a film (config `film_perspective.speaker_labels`): shown while the person speaks, `lead_s` before and `tail_s` after, one label for turns less than `merge_gap_s`
    apart; a descriptor of at most `max_descriptor_words` complete words tells apart people who share a title (when that does not tell them apart, `max_descriptor_words_when_shared` is the hard limit of the longer descriptor). The label is drawn on the left, its lower edge `bottom_fraction` of the frame height above the bottom edge (owner order 2026-12-10)."""

    enabled: bool
    lead_s: float = Field(ge=0)
    tail_s: float = Field(ge=0)
    merge_gap_s: float = Field(ge=0)
    max_descriptor_words: int = Field(ge=1)
    max_descriptor_words_when_shared: int = Field(ge=1)
    restate_min_prefix: int = Field(ge=3)          # a descriptor word that starts with the same this-many letters as a word of the title only restates the title and is dropped
    bottom_fraction: float = Field(gt=0, lt=1)
    languages: dict[str, LabelWords]


class FilmPerspectiveSettings(BaseModel):
    """The multi-perspective mode of a production film (owner order 2026-12-09: mandatory in every film, English first): a central narrator (the language's voice) hands over to people who lived the story, in the
    first person, replacing selected paragraphs of the spoken text. `languages` that get it; `chunk_beats` beats per model call; a turn is `min_turn_words`..`max_turn_words` long; the people's words are
    `min_character_word_share`..`max_character_word_share` of the film; no turn in the first `skip_first_beats` or the last beat, at most `max_consecutive_beats_with_turn` beats in a row with one, at most
    `max_roles` people; `max_rounds` repair rounds; `handover_pause_ms` between two speakers inside a beat; a person's blocks are voiced by the audio-drama stack (`app/audiodrama/film_voices.py`); at most
    `max_fillers_per_turn` hesitation sounds in one turn and the fillers a person's traits ask for are checked from `min_filler_role_words` words."""

    languages: list[str]
    chunk_beats: int = Field(ge=2)
    max_run_source_words: int = Field(ge=10)                # one assigned run of paragraphs holds at most this many words of the narration: the turn that replaces it then stays inside `max_turn_words`
    call_attempts: int = Field(ge=1)                         # tries of one model call when the gateway cuts its answer off (the stream ends without a finish reason)
    cast_part_min_share: float = Field(ge=0, lt=1)          # a part of the story whose cast plans less than this share of its words is refused (the late parts, the investigation and the court, have few people who lived them); the film as a whole is held to `min_share` before anything is written
    max_questions_per_turn: int = Field(ge=0)               # a person may ask himself or herself a question ("What was I supposed to do?"); more than this many is the narration's habit
    lead_in_gap_beats: int = Field(ge=1)                     # the narrator introduces a person again only when the person comes back after this many beats
    max_person_share: float = Field(gt=0, le=1)             # no one person tells more than this share of the words a part of the story gives to the people (one detective must not tell the whole investigation)
    max_lead_in_words: int = Field(ge=5)                    # the narrator's hand-over (who the person is, how the person is connected to the story) is at most this long
    speaker_labels: SpeakerLabelSettings
    gender_cues: dict[str, GenderCues]         # per language
    premade_first_languages: list[str]                     # languages whose premade voices come first in the cast (the English film's cast); in every other language the native library voices come first and the premade ones are a fallback
    cast_beats: int = Field(ge=2)                           # the cast pass reads the story this many beats at a time (a call over the whole story is cut off by the gateway); the cast so far is given to the next part
    min_turn_words: int = Field(ge=1)
    max_turn_words: int = Field(ge=10)
    target_share: float = Field(gt=0, le=1)                 # the share of the film's words that the people tell in their own voices (the owner wants half): each chunk is asked for it
    owner_story_min_share: float = Field(gt=0, le=1)        # the gate for a film made from an owner-written story (owner decision 2026-12-11, case 452: "39% is ok"); every other film is held to `min_share`
    min_share: float = Field(gt=0, le=1)                    # the gate: a film whose people tell less than this share of its words after `share_rounds` extra rounds is refused (the stage stops with the share and the reason)
    exchange_min_words: int = Field(ge=1)                   # a turn inside a documented exchange (turns of different people in a row inside one beat) may be this short
    skip_first_beats: int = Field(ge=0)
    skip_last_beats: int = Field(ge=0)
    max_roles: int = Field(ge=1)
    max_rounds: int = Field(ge=0)
    handover_pause_ms: int = Field(ge=0)
    max_fillers_per_turn: int = Field(ge=0)
    min_filler_role_words: int = Field(ge=1)
    voice_tones: dict[str, list[str]]                      # filler class -> the tones of voice (CastVoice.tone) fit for it, best first: a grieving relative gets a subdued voice, never a bright one
    person_state: dict[str, PersonState]                 # filler class -> the grief class and the starting feeling the performer is told for a person of that kind
    blocked_nonverbal: list[str]                           # sounds of the nonverbal table a person's performance never gets (a sound-model sound that is heard as another speaker: a swallow)
    craft_checks: list[str]                                # the craft checker's checks (methods of `CraftChecker`) every turn is held to; a finding makes the performer redo the pass
    hiss_levels_retaken: list[str]                         # the noise listener's hiss answers for which a turn is voiced again
    listener_checks_enabled: bool                           # false: no listener model hears a turn (the film runs while the listener route is down); every turn records that the check was off by config
    listener_attempts: int = Field(ge=1)                    # tries of a listener model call on a turn (a provider answer that is empty or an error is tried again)
    listener_backoff_s: list[float]                         # the waits between those tries; the last one is repeated
    person_register: str                                   # the register line of every person's card
    record_phrases: dict[str, list[str]]                   # per language: phrases of a record, a court or a press release; a turn that holds one restates the record instead of telling what a person lived
    personal_words: dict[str, list[str]]                   # per language: the first person singular (I, my, me): a turn holds at least one
    plural_first_person: dict[str, list[str]]             # per language: "we" words that count as the first person of an officer, examiner or judge who speaks for a group ("the officers who searched")
    lost_name_exempt: dict[str, list[str]]                # per language: capitalized words of an institution that a person may leave out when telling it (the facts check does not ask for them)
    repeat_scale_words: int = Field(ge=1)                 # the craft rules on repeated words are made for a short line: they grow with every this many words of a longer turn
    max_formal_word_share: float = Field(gt=0, le=1)       # judges and prosecutors (filler class judge) tell at most this share of a chunk's words: they only voice documented statements
    min_lived_share: float = Field(ge=0, le=1)             # of the words the people tell in a chunk (from two turns) at least this share is by people who lived it (`lived_classes`: finders, witnesses, relatives)
    lived_classes: list[str]
    expert_classes: list[str]                              # filler classes of officers, examiners and judges
    max_expert_turn_share: float = Field(gt=0, le=1)       # of the turns of a chunk (from two turns) at most this share by those roles: the people who lived it (finders, witnesses, relatives) speak too
    blocked_statements: dict[str, list[str]]               # per language, regular expressions of what no first-person turn may say: a grief label the owner removed ("I am broken"), a confession in a killer's voice, sexual violence
    blocked_standings: list[str]                           # roles whose standing the model gives as one of these (a perpetrator, a defendant, a suspect) get no turn: convicted persons never speak in a voice of their own
    blocked_role_words: dict[str, list[str]]               # per language, words that make a role title a perpetrator's or defendant's
    avg_sentence_words: dict[str, float]                   # filler class -> the longest average sentence of its turns (grief and fear speak in short, broken sentences)


class GenderForm(BaseModel):
    """One word of a language in its masculine and feminine form (an adjective or participle a person says about themselves: "seul/seule"); `anywhere` true: the form is wrong in every sentence of the speaker, not only after a first-person marker ("obrigado/obrigada")."""

    male: str
    female: str
    anywhere: bool = False


class GenderAgreement(BaseModel):
    """What a language needs for gender agreement of the adapted text (owner order 2026-12-10): `note` is told to the model, `markers` are the first-person words after which a speaker's adjective, participle or role noun
    follows ("je suis", "estoy", "ich war"), `forms` the word table the deterministic check uses (the role nouns of `speaker_labels.languages[...].gendered_titles` are checked too). A language without grammatical gender has an empty table."""

    note: str
    markers: list[str]
    forms: list[GenderForm]
    plural_markers: list[str] = []          # lower case words that, directly before a role noun, make it a plural group («die Arbeiter»: the German plural has the masculine form) and no person of the other gender
    generic_words: list[str]          # man / woman, lower case: a word that names a sex everywhere in a text (the victim is a woman, a witness a man) is no role noun of the speaker and is never checked against the speaker's gender


class LengthFitSettings(BaseModel):
    """The length of an adapted film text against the product limit (`documentary.max_film_minutes`). `target_minutes` is the estimate a text is brought to (below the limit, because the real film is as long as
    its estimate or up to 8 percent shorter: measured on films 265, 274, 279 of case 448); `plan_pause_minutes` is the pause time of the audio plan that the adaptation cannot see yet (measured 1.7 on case 448).
    The condense tool (`length_fit.py`, agent `agent`) trims only narrator words: a paragraph keeps `min_paragraph_share` of its words, it asks for `ask_overshoot` times the words that must go (a model cuts less
    than asked), `chunk_beats` beats per call, `max_rounds` answers per chunk and `max_passes` passes over the film; `last_resort_turns` lets the last pass shorten a person's turn too."""

    agent: str
    target_minutes: float = Field(gt=0)
    plan_pause_minutes: float = Field(ge=0)
    min_paragraph_share: float = Field(gt=0, le=1)
    ask_overshoot: float = Field(ge=1)
    chunk_beats: int = Field(ge=1)
    max_rounds: int = Field(ge=0)
    max_passes: int = Field(ge=1)
    last_resort_turns: bool


class FilmAdaptationSettings(BaseModel):
    """The native adaptation of a film's spoken text (owner order 2026-12-09): a language of `languages` gets its spoken version made FROM the `source_language` spoken version (same beat ids, same paragraphs, the
    same people on the same paragraphs), adapted into the language so it reads as written for it, not translated, in `chunk_beats` beats per model call and at most `max_rounds` repair rounds; a paragraph is
    `min_length_ratio`..`max_length_ratio` of its source's words. This is the only way another language gets a spoken text: a language that is adapted and has no source stops the stage with the reason."""

    source_language: str
    languages: list[str]
    chunk_beats: int = Field(ge=1)
    max_rounds: int = Field(ge=0)
    min_length_ratio: float = Field(gt=0)
    max_length_ratio: float = Field(gt=0)
    english_only_words: list[str]            # words of the source language that (almost) no other Latin-script language uses: one left in an adapted text (not in the names the model listed) is an unadapted word
    english_words_valid_in: dict[str, list[str]] = {}   # language -> words of `english_only_words` that are also real words of that language ("her" is Turkish 'every' and German 'hither'): not checked there
    class_forbidden_words: dict[str, dict[str, list[str]]]      # language -> filler class (or "narrator") -> spoken forms that kind of speaker never uses (an officer's clean speech, the narrator's plain style)
    attached_prefixes: dict[str, list[str]] = {}   # language -> one-letter words and articles written in one piece with the next word (Arabic و "and", ب "in", ال "the"): a name behind one still counts as written
    attached_suffixes: dict[str, list[str]] = {}   # language -> endings written in one piece with a name (German possessive: Sarahs): a name inside one still counts as written
    gender_agreement: dict[str, GenderAgreement]       # language -> the gender rules of its text (see GenderAgreement): every adapted language has an entry
    gender_window_words: int = Field(ge=1)            # a form counts as the speaker's own when it stands within this many words after a first-person marker
    gender_review_agent: str                          # the agent of the one review call per chunk that lists the words of an adapted text that contradict a person's gender
    gender_repair_agent: str                          # the agent of the targeted repair of a finished text (`gender_repair.py`)
    gender_repair_max_rounds: int = Field(ge=0)       # repair rounds per flagged paragraph or title set after the first answer
    gender_repair_max_changed_share: float = Field(gt=0, le=1)   # of the words of a repaired paragraph: more changed words than this (or the minimum below) is a rewrite and refused
    gender_repair_min_changed_words: int = Field(ge=1)           # a short paragraph may change at least this many words (a noun with its article and pronoun)
    not_names: list[str]                    # capitalized words of the source that are no names (months, weekdays), folded: they are written in the language's own way and not checked as names
