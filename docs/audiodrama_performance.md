# Audio drama: performance and space (design note, 2026-12-06)

Owner's verdict on the first drama mixes: everybody reads a text aloud at the same speed, the tone never changes inside a sentence, and the mix has no sound engineering. This note says what we
found out, what we measured, what we build, and what stays unproven because nobody on the machine can hear.

## 1. Sources (read 2026-12-06; the fetch tool summarises pages, so wording is not verbatim)

ElevenLabs
- Models: Eleven v4 is the documented flagship (90+ languages, 100,000 characters), v3 the previous generation; Persian (`fa`) is listed for both. https://elevenlabs.io/docs/overview/models
- Audio tags are free text in square brackets, treated as direction and not spoken: documented are `[laughs]`, `[laughs harder]`, `[starts laughing]`, `[whispers]`, `[sighs]`, `[exhales]`,
  `[sarcastic]`, `[curious]`, `[excited]`, `[crying]`, `[snorts]`; the blog adds `[gasps]`, `[clears throat]`, `[chuckles]`, `[slowly]`, `[shouts]`, `[softly]`, `[interrupting]`, `[overlapping]`.
  A tag can be read aloud or turn into an effect; tags work best where the voice's training had that delivery; nothing in the docs says they work in Persian. https://elevenlabs.io/docs/best-practices/prompting/eleven-v3 and https://elevenlabs.io/blog/v3-audiotags
- Punctuation: an ellipsis adds pause and weight, CAPS emphasis, a line break a longer beat, a hyphen marks an interruption, "uhhh..." an unfinished sentence. No SSML `<break>` on v3/v4.
  Voices trained on filler sounds ("uh", "ah") treat pauses differently. There is no official recipe for "um/uh" fillers: writing them into the text is the only documented route.
  https://elevenlabs.io/docs/overview/capabilities/text-to-dialogue
- Text-to-dialogue: at most 10 voices and 2,000 characters per request, `previous_text`/`future_text` 100 characters, effects (`audio_effects`: distance, environment, pan, filter presets such as
  phone, old radio) apply to the whole dialogue and not per speaker. https://elevenlabs.io/docs/api-reference/text-to-dialogue/convert
- TTS `voice_settings` (stability, similarity_boost, style, speed, speaker boost) are per request; the page gives no ranges and no model support. https://elevenlabs.io/docs/api-reference/text-to-speech/convert

Radio-drama craft
- Perspective: the ratio of direct voice to room reverb is the main distance cue; close miking within about a foot, distant miking about as much reflection as direct sound; occlusion (a wall) blocks
  direct sound and reverb, so level goes down and a low-pass closes; a low-pass on one character separates the audience from them. https://designingsound.org/2013/08/21/auditory-perspective-putting-the-audience-in-the-scene-2/
- Depth: about a 3 kHz high cut for the most distant position (Sound On Sound). https://www.soundonsound.com/techniques/how-create-depth-field-your-mixes
- Telephone band about 300 Hz - 3 kHz (high-pass 400-500 Hz, low-pass 2.5-3 kHz in tutorials). https://larryjordan.com/articles/telephone-audio-effect/
- Panning in fiction podcasts is by angle, characters keep their place and footsteps and distance carry movement. https://descript.com/blog/article/scene-blocking-and-staging-how-fiction-podcasts-keep-your-ear-on-the-action
- Not found in any source: BBC-specific numbers, a cut-off for "behind a door", an old-radio band, a ducking depth, a pre-delay rule that sources agree on. Every such number in our config is a
  starting point chosen by us, not a sourced value.

Disfluency
- Filled pauses and repairs are normal in everyday speech (fillers up to about a fifth of the words in some conversations); a closed-mouth "hmm" signals uncertainty. https://en.wikipedia.org/wiki/Speech_disfluency
- Persian fillers («ام...», «اِ...», «خب...», «یعنی...», «آخه...») are our own knowledge as a Persian-speaking product; no source confirmed their frequency. Nothing was found on speech rate by certainty or
  emotion, nor on laughing or effort speech: those rules (slower and filled when unsure, faster and clean when sure ...) are design decisions to be judged by the owner's ear.

## 2. What we measured on the real API (eleven_v4, Persian, 2026-12-06)

- `speed` in `voice_settings` (0.75 and 1.25), `stability` (0, 1) and `style` (0.8) did NOT change the duration of a take at the same seed (2.24 s each; the files differ, so the call is accepted).
  Speed is therefore done by us: a time-stretch of the voiced segment (ffmpeg `atempo`, pitch kept). Stability and style are still sent (they change the audio) but their effect is unproven.
- Written fillers are voiced: «ام... فکر می‌کنم... اِ... مال آدمه.» took 4.40 s against 2.24 s for the plain sentence. A speech recognizer (the app's Whisper) drops «ام» and «اِ» (and
  often «مم»), so an ASR round trip cannot prove a filler, it can only show that no word was lost.
- A written laugh «هه هه...» is voiced (3.76 s) but not recognised. `[laughs]`, `[sighs]`, `[strained]` change the duration, none is spoken as a word. Whether a tag really makes a laugh is not
  provable without ears.
- `previous_text`/`next_text` are accepted for `fa` and change the output (1.92 s against 2.24 s): we send the neighbouring segments of the same line.
- The sound-generation API makes human non-speech sounds (laugh, chuckle, sigh, breath, gasp, grunt, swallow, sob, throat). The app's audio-listening model labelled them laughter, sigh, gasp,
  panting, throat clearing, with naturalness 3-4 of 5 (proxy, not a gate); some were mislabelled (a "sob" heard as a yawn, a "grunt" as a groan, a female "sigh" as humming).
  The sounds are language-neutral, so they come from this API and not from the voice, in the gender of the speaking voice.

## 3. Design

A line is not a sentence given to a voice. It is a performance made of SEGMENTS.

1. Writing. After the English-gated screenplay exists, a performance pass (writer role; one reviewer pass over the new character segments; code checks first) rewrites each line as the person would
   say it, in the screenplay's own markup: `<unsure speed=0.8>ام... فکر می‌کنم... <sure>مال آدمه. <swallow>`. A delivery marker (config `performance.deliveries`: speed factor, stability, style, tag,
   gap before, level) holds until the next; a sound marker (config `performance.nonverbal`) places a body sound. Fillers come from the language's table (`performance.fillers`; Persian filled, other
   languages empty until they are done); the expected number per 100 words per character comes from its BehaviorProfile (`hesitation_behavior`, config `filler_rate`). Code refuses an answer in which
   facts or numbers changed, the narrator's words changed, an `<unsure>` segment has no filler, a scene has one perspective for everyone, or a marker is unknown or outside the limits.
2. Voicing. Every speech segment is voiced alone (neighbour segments as `previous_text`/`next_text`), cut at its first and last word, time-stretched to its speed, put at the level of its delivery,
   and joined after the gap its delivery asks for (crossfade 15 ms). Sounds run into the next speech by their overlap. Word times follow, so the timeline still uses real word times. Segments are
   cached by hash; a change of the config makes a new take name.
3. Space. Per scene one acoustic space (`space.spaces`: reverb time, early reflections, damping, reverb level, room tone prompt) and one listening point. Per line a perspective
   (`space.perspectives`: level, high/low-pass, proximity boost of the lows for a very close voice, whether the room is heard, phone/radio band and drive): close, mid, far, very far, door, next
   room, blanket, paper, phone, radio, window, intimate, narration (outside the scene, dry). Physics we use: the voice gets quieter and duller with distance while the room reverb stays where it is
   (so the direct-to-reverb ratio falls), the first reflection arrives later with distance, occlusion closes a low-pass, a very close voice gains low end. Reverb is two uncorrelated channels
   so the room is wide while the dry voice is panned. A room tone loops under each scene and ducks under speech.
4. Checks (after mixing, findings for the owner): monotone speed across everything or across roles, unsure speech without fillers, fillers per 100 words far from the traits, one perspective in a
   scene, no body sounds, no delivery change inside lines.
5. Voices. The cast comes from the pool of the drama's own language (`voices_by_language`; Persian: Amitis, Hengameh, Aran, Mard, Arash, Mohammad, Hamid, Mohsen; Connery, Aylin and Sorena removed
   by the owner), the narrator is Bill for every language. Only two women are in the Persian pool: the library voices (Niloofar, Farideh, Setareh, Roya, Mitra ...) must be added by the owner to
   "My Voices" to be usable.

## 4. What cannot be shown by measurement

Whether it sounds like people, whether a laugh is a laugh, whether the filler sounds Persian rather than foreign, whether the room feels right. The measurements (words per second per delivery,
pauses, spectral centroid / level / reverb tail per perspective, LUFS, an ASR round trip, a non-gating audio-listener opinion) show that the machinery does what it is told, not that the result is good.
The owner's ears decide; all numbers in `performance` and `space` are meant to be tuned by his notes.
