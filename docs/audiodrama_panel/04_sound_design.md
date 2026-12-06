# Panel 04: Sound design and re-recording mix (expert 4 of 6)

Role: sound designer / re-recording mixer. Scope: ambience, foley, walla, music, transitions, perspective, silence. Nothing here was heard (nobody on the machine can hear); measurements are numbers, judgement is marked **[own]**. App code untouched.

## 0. Sources (read 2026-12-06; the fetch tool summarises, so wording is not verbatim)
- ElevenLabs sound effects: 0.1 to 30 s per call, `loop` makes seamless repeats, `prompt_influence` high = literal; model `eleven_text_to_sound_v3` follows multi-part prompts better; **`eleven_text_to_sound_v2` is deprecated and removed 2027-03-01**; describe action, setting, atmosphere; "ambience" wording helps. https://elevenlabs.io/docs/overview/capabilities/sound-effects
- ElevenLabs music: 3 s to 5 min, instrumental possible ("instrumental only" in the prompt, default prompts get lyrics), name genre, mood, instruments, tempo; underscore: calm specific words, "dead room"; loops: bars, BPM, key, exclusions; "solo cello" isolates an instrument. https://elevenlabs.io/docs/overview/capabilities/music/best-practices
- List prices (USD, all plans): sound effects 0.12 per minute, music 0.15 per minute (plus 1.50 per finetune), voice isolator 0.12 per minute. https://elevenlabs.io/pricing/api (third-party pages quote other music prices; ElevenLabs' own page was used).
- Reverb is the main cue for room size, listeners calibrate it within seconds; a low-pass on one character separates the audience from him; shifts between times and places can be linked by continuing a sound thread while the acoustics vary (comment citing Bordwell/Thompson on Citizen Kane). https://designingsound.org/2013/08/21/auditory-perspective-putting-the-audience-in-the-scene-2/
- Level of ambience/music under speech: Fraunhofer/Salford study recommends at least 10 LU between commentary and music, at least 15 LU between commentary and ambience (hearing-impaired listeners). BBC guidance: music down 4 dB after the final mix. https://salford-repository.worktribe.com/OutputFile/1489990 (via search summary). Fiction-podcast loudness "around -16" is hearsay from one interview, no relative music/ambience numbers exist there. https://www.izotope.com/en/learn/11-tips-for-mixing-and-sound-designing-a-fiction-podcast
- German radio-play theory: Blende (in, out, cross, through) is an own design tool for scene linking and for space, time and frequency; "Atmo" is the typical sound of a place; a cut counts as a sign only when audible; music binds action to a place by motif. https://zop.zb.uzh.ch/bitstream/123456789/3046/1/Huwiler_Zeichen_im_H%c3%b6rspiel_2022.pdf (search summary). No source found for flashback conventions (reverb/tone as time marker): those are **[own]**.
- Not found anywhere: walla recipes, Persian crowd sound, ducking depth, BBC numbers; unsourced numbers are starting values.

## 1. Experiments (real API, 2026-12-06)
| id | call | result |
|---|---|---|
| office_v3 / office_v2 | police-office ambience, 15 s, loop, v3 vs v2 | both 200; v3 -33.2 LUFS, v2 -24.8 LUFS (v2 is 8 LU louder, v3 is accepted with `loop`) |
| kitchen_v3 | fridge, kettle, TV murmur in another room, 15 s loop | -41.2 LUFS (very quiet) |
| walla_fa | "people speaking Persian in a waiting room, indistinct" 15 s loop | -33.2 LUFS, LRA 1.9 (stable); whether it sounds Persian is unverifiable |
| court_v3 | crowd murmur then gavel x3 then silence, 12 s, no loop | 200, but the level curve shows a rise at ~7 s to ~-38 dB RMS from -44 (a swell, not a gavel strike plus hush; whether a gavel is audible: not verifiable) |
| present_motif / past_motif | music 20 s each, instrumental, cello vs guitar | 200, exact 20.06 s / 20.01 s; -13.2 / -14.5 LUFS |

Credit header: 11 credits per second of sound (165 for 15 s), not the 40/s of the docs page. Music returned no cost header.
**Key finding on our own files:** the room-tone files of Test 1 in `data/audiodrama/sounds` measure -65.3 and -56.2 LUFS before the mixer applies its further `bed_gain_db` of -26 to -29. The voice sits at -20 LUFS. The beds are therefore 55 to 75 LU under the voice and inaudible. Matching it: in the finished mp3 11 gaps of >= 1.5 s are below -60 dBFS (digital silence). Sound-generation output must be loudness-normalised before gain staging. Also `ElevenLabsSoundProvider` hard-codes `eleven_text_to_sound_v2` for loops (deprecated).

## 2. Critique of Test 1 sound (owner points 1, 4, 5, 6, 7, 11)
- **Pt 1 scene starts/ends:** scene gap is 1.2 to 2.5 s of silence (`scene_gap_min/max_s`), and the silence is dead (see above). A hard cut into the first voice. Scene 1 starts with a narrator disclaimer then a man shouting "leave it" with no establishing bed (a dog/grass cue is a 5 s event, not a bed). Scenes end on the last word, no tail.
- **Pt 4/6 who/where:** the only place cues are one-shot events (teacup, door+chair), 3 to 5 s, placed after the first line. No walla, no overheard colleagues, no spot sounds that belong to the space. Perspective cannot say "police office" because the room tone is inaudible and the "office" space was never used (spaces in Test 1: outdoors, small_room only).
- **Pt 5 time:** zero music cues in the whole 5:10 (the plan has only sfx). Time shifts are marked only by the narrator's words and a silence. No fade-in mid-conversation, no fade-out of a past voice. Nothing is available to the ear as a "style of time change".
- **Pt 7 courtroom:** `courtroom` space exists (rt60 1.6 s) but no crowd, no gavel cue, no clerk's call; the test did not reach it.
- **Pt 11 different background per voice:** measured `centroid_change_hz` for "close" is -58 to -173 Hz and `room_to_voice_db` about -20 dB: our shared room is 20 dB under a voice that carries its own baked-in room. Our reverb adds a second room on top of whatever the TTS recorded, it cannot hide it.

## 3. (a) Location library
Principle **[own, standard craft]**: each location = 4 layers: BED (continuous, loop 20 to 30 s, loop=true, v3) + SPOTS (one-shot, 2 to 5 s, 3 to 5 per space, placed with the action) + WALLA (indistinct crowd bed or, better, real overheard lines) + FOLEY (movements tied to a speaking character). Beds are cached per prompt hash and shared by every case. Entry: BED fades in 3 to 5 s BEFORE the first voice (the listener hears the place first), one SPOT in the first 4 s that names the place, and the first spoken lines contain a name/role/place cue (script expert's duty). The bed stays under the scene at the level of section 6 and gets a 2 to 3 s tail after the last word.

Prompt style from the docs: action + setting + atmosphere, "no music, no intelligible speech". Overheard speech is not requested from the SFX model (it makes babble, not Persian words); for a police office or court the **foreground background-dialogue** is TTS: short Persian lines by 2 to 3 pool voices, perspective `far`/`next_room`, 0.3 to 1.2 s each, -14 to -10 dB under the main line **[own]**.

| location | bed prompt (v3, loop, 25 s) | spots (one-shot) | walla / overheard | foley with the actors |
|---|---|---|---|---|
| police office | "Open-plan police station office ambience, distant telephones ringing, keyboard typing, a printer, footsteps on linoleum, no music, no intelligible speech" | phone ring, door buzzer, radio squelch, "folder dropped" | 2 colleagues in Persian (case talk, a joke), `far`; a name call "جناب بازپرس" | chair, paper, pen, coffee cup |
| crime scene (park/field) | "Open field, light wind in grass, distant birds, faint far traffic, no voices" | police tape flutter, car door far, radio squelch, latex gloves | officers' murmur `very_far` | footsteps on grass, dog panting |
| victim's home (family kitchen) | "Family kitchen in the evening, refrigerator hum, kettle slowly boiling, a distant television in another room, no speech" | kettle click, cup on saucer, TV news jingle | TV murmur as a bed in `next_room` | cutlery, chair, tissue |
| courtroom | bed: "Large courtroom, a crowd of spectators murmuring and shuffling on wooden benches, big echoing hall, no intelligible speech" (loop) | gavel x3 (separate 3 s spot, "hard wooden gavel strike, three times, no crowd"), heavy door, pages | the crowd bed swells at the entrance then is cut by the gavel and drops to a quiet bed at -6 dB, clerk's call by TTS | pages, chair scrapes |
| street | "Suburban street, passing cars at some distance, a far dog, no speech" | car door, bike | passers-by `far` (2 short TTS lines) | steps on pavement |
| car | "Interior of a parked car, faint engine idle, rain on the roof, no speech" | door close with heavy thunk, seatbelt, ignition | none | seatbelt |
| phone | no bed: line hiss only (our `phone` perspective, drive 0.25 + 0.5 s ring-in) | ring tone before the answer, click on hang-up | the caller's room at -20 dB low-passed 2.5 kHz | none |

## 4. (b) Transition grammar **[own unless noted]**
Principle sourced: Blende is a design tool; a link by a continuing sound thread over changed acoustics. Durations are starting values.

| move | recipe |
|---|---|
| present to new place, same time | outgoing last word, scene tail: bed runs on 1.5 s and fades 2 s (cos curve), 0.8 s near-silence with only the tail of the old room, new bed fades in 3 s (cos) starting 0.5 s before the new first word, one spot in the first 4 s |
| PRESENT to PAST (owner pt 5) | present music motif ends on its last note; short silence 0.6 s; **past bed** (different warm bed) plus the **past motif** fades in 2.5 s linear INSIDE an already running conversation (the first line starts mid-sentence at 40% of its level and rises over 1.5 s); no narrator announcement needed, a date line may follow later |
| PAST to PRESENT | the past voice's last sentence completes; bed and past motif fade 3 s (log curve); then **1.2 s silence, no bed** (the "gap" the owner asked for); then present motif sting 2 to 3 s into the present bed; first present line after 0.5 s |
| grief carries | one low drone (cello pedal) under every post-death scene at -32 LUFS |
| end of scene without music | never a hard cut: tail 1.5 to 3 s of bed; after heavy lines extend to 3.5 s with the bed at -6 dB |
| silence | use true room-tone silence (bed at -45 LUFS), never digital zero: digital silence reads as an error. Pause of 2 to 4 s before a heavy line is allowed, the app's scene gap of 1.2 to 2.5 s keeps its role |

## 5. (c) Music strategy **[own; ElevenLabs capabilities sourced]**
- **Motif families (instrumental, generated once, cached by prompt hash, shared by cases):** (1) PRESENT-INVESTIGATION: low solo cello, slow two-note motif, 60 BPM, pad, no drums; (2) PAST-ALIVE: fingerpicked guitar and light piano, 80 BPM, warm, major with a bittersweet turn; (3) GRIEF: sustained strings, single low pedal, no melody, slow; (4) COURT: sparse timpani and low brass pulse, formal; (5) TENSION: a pulse and a rising pad for reveals; (6) a 3 s sting (solo cello, one note) as the common signature.
- **Count per 5 minutes:** 3 to 5 cues: opening 15 to 20 s main theme, 1 sting per time change, 1 underscore bed of 30 to 40 s at the most emotional scene, 1 closing 10 s. More music means less contrast. Silence as a cue is as valid as a cue.
- **Time identity:** same motif plays in 2 timbres: past = guitar/piano version, present = cello version; the listener learns the pair within one change. Needs 2 variants of each, generated in the same key and BPM ("same melody" cannot be commanded; keep the descriptors identical except instrument).
- **Ducking:** music under speech -10 LU relative to the voice (sourced minimum), 0.6 s attack, 0.25 s release (the current ramp 0.25 s is symmetric: make attack 0.4 s, release 0.8 s), full level only in gaps and stings; sting at -22 LUFS.
- **Cache and cost:** keys = prompt + length + model; the same file feeds all cases and all languages (sounds are language-neutral); 6 families x 2 variants x 30 s = 6 min = **USD 0.90 one time** by the listed price. Do not regenerate per case.
- **Loops:** instrumental music has no loop flag in the pages I read; for beds use 30 to 60 s and cross-fade (the mixer's 0.5 s loop crossfade is OK for tones, use 2 s for music) **[unverified]**.

## 6. (d) Mix hierarchy and levels
Reference: voice take integrated -20 LUFS after the app's per-take normalisation; master target now -20 LUFS, true peak -1.5 dB (measured Test 1: -20.3 LUFS, LRA 7.1, peak -1.6).
| layer | level vs voice (LU, measured by short-term loudness of the layer alone) | source |
|---|---|---|
| dialogue | 0 | |
| walla (TTS overheard lines) | -12 to -16 | **[own]** |
| ambience bed (room tone) | -15 to -18 (>= 15 sourced), plus the duck of -3 dB under speech (not -4 to -6) | Salford **[sourced min]** |
| music underscore | -10 to -14 (>= 10 sourced), stings -2 to 0 | Salford, BBC -4 dB final tweak |
| spot fx | peaks -8 to -4 dB under the voice peak, a gavel/door -2 dB | **[own]** |
| scene-change music/sting | -2 to +1 | **[own]** |
Rule of the pipeline: after generation **normalise every sound file to a reference LUFS** (beds -35 LUFS, spots -28, music -25) then apply the table's offsets; stop using blind `bed_gain_db` against files of unknown level (the -65 LUFS case above).

## 7. (e) Perspective (13 per-line settings): critique
Good: static distance via level, low-pass, send, pre-delay is the sourced physics. Missing for ONE listening point per scene:
1. **A voice's baked room.** TTS clips have their own room. Our reverb cannot remove it (see Pt 11 numbers). Fix candidates: (i) ElevenLabs Voice Isolator ($0.12/min, priced, **effect on baked-in reverb unverified**, test on 3 takes) before the room; (ii) a spectral de-reverb (e.g. a plain open-source tool) then our room; (iii) a common "glue": continuous bed audible at -35 LUFS under all, plus our room convolved onto ALL voices at the same send so every voice shares the same early reflections; (iv) EQ-match all voices to one reference curve in the same space.
2. **One IR set per scene, with the listener inside it.** Position is fixed by `pan` plus `perspective`, but there is no map: who stands where. Need a scene seating plan (angles), a fixed listening point, characters keep their place unless a stage direction moves them.
3. **Movement.** A character who walks in, opens a door or leaves needs a perspective ramp inside the line (door to mid to close over 0.5 to 2 s) with footsteps. Static per-line labels cannot approach.
5. **Narration** is dry/no room, correct as an outsider, but at -213 dB room-to-voice it breaks the scene when the narrator speaks into a scene's bed: keep the bed under him (ducked), only the room is absent.
6. **Phone** lacks the other end's room (-20 dB, low-passed) and ring-in / click.

## 8. (f) Cost model (list prices, USD; EUR approx 0.92 **[assumed rate]**)
- Beds: 11 locations x 25 s = 275 s = USD 0.55 one time (shared by all cases and languages).
- Spots per case: ~12 new spots x 3 s = 36 s = 0.07 (cache by prompt; 50% hit after a few cases).
- Music: library 6 min = 0.90 one time; per case at most 2 case-specific cues x 30 s = 0.15.
- Voice isolator (if used): 0.12 per minute of voice; 5 min drama = 0.60 (only if the test works).
- Per 5-minute drama after the library exists: about 0.10 to 0.25 USD = 0.02 to 0.05 per minute. For a 40-minute drama: about 0.8 to 1.5 USD. Negligible against the voice cost; do not economise on sound quality.
- Measured here: 72 s of sound (792 credits by header) + 40 s music; at list price 0.144 + 0.10 = USD 0.244 = about 0.22 EUR. The account's real billing for music/sound is not visible (the key cannot read the subscription), so the EUR number is calculated, not measured.

## Open questions for the other experts
- Script/dramaturgy: where is the place and identity set in words (name, role, place) in the first 2 lines, so that my spot sound is confirmation, not the only cue?
- Voice/performance: is a scene-long emotional curve available so that music's grief drone can follow it?
- Structure: how many scenes per 5 minutes after merging (fewer, longer scenes means fewer transitions)?
- Mastering: delivery LUFS (-20 versus -16) and loudness range for car/phone listening?
- Persian ear: does TTS walla sound natural in Persian? only the owner can judge.

## Risks
- I could not hear anything: all prompt results, loop seams, gavel, Persian crowd and every level are numbers or untested guesses.
- The sound model is non-deterministic and may add speech-like babble or music to beds; each bed needs an owner listen once, then it is cached.
- Voice isolator may not remove room character, or may make voices thin.
- v2 loop models disappear 2027-03-01; the provider must use v3 for loops.
- Over-layering (many layers) will cover dialogue; keep to bed + one spot + one walla at a time.
- Prices differ between third-party pages; the ElevenLabs pricing page was used and the real account cost is not visible.
