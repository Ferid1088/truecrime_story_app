# Panel 02: Voice director (performance, emotional continuity, ElevenLabs reality)

Status: brainstorm input, no code changed. I cannot hear; everything about "sounds right" is unproven. Marks: [S] sourced, [M] measured by me today, [O] own judgement or own start value.

## 0. Core diagnosis

Test 1 sets an emotion per LINE (`<joyful>`, `<grief>`, `<crying>`) and the performance pass picks it with no memory. An actor does the reverse: the actor owns a STATE that runs through the whole piece and a line only moves it a little. Fix: every character carries a state; every line records the state it starts in, what moves it, and where it ends. Delivery markers are then derived from the state, not picked freely.

## 1. Emotion continuity model (point a)

### 1.1 State vector per character [O, built on the sourced finding that sad speech is lower, slower and quieter: Juslin/Laukka via Pell et al. 2009, Yildirim 2004]

Values 0..1, one record per character:
- `grief` (G): 0 before the death is known to that character, jumps only at the "learning" trigger, afterwards NEVER below `grief_floor` (close family 0.6, friend 0.4, police 0.1, stranger 0). It may be masked (professional, formal), not deleted.
- `arousal` (A): calm to agitated (shout, pressed, fast).
- `valence` (V): -1..+1 (cheerful vs gloomy), baseline from the character profile.
- `tears` (T): 0 dry, 0.3 thick voice, 0.6 voice breaks, 1.0 crying through the words.
- `control` (C): how much the person holds back (father: high, mother: low). Control scales every step down.
- `warmth` (W): toward the addressee (see section 2).
- `fatigue` (F): rises over the drama for close family; slows the tempo.

Phase flag per scene: `before_death` (past): G=0 for everybody, V and A baseline plus 0.15 (relaxed, owner point 5); `after_death`: floors apply. A flashback to "before" lifts the floor for the characters IN the flashback, but the scene that returns to the present starts with the pre-flashback state (carried, see 1.4).

### 1.2 Allowed transitions between consecutive lines of the SAME character [O start values]

Per line step: |dA| <= 0.25, |dV| <= 0.3, dT <= +0.25 up, -0.15 down, dG: 0 (G only changes at triggers).
- Build-up: crying needs at least 2 lines of ramp (T 0.0 -> 0.3 -> 0.6), each ramp line with a physical sign (swallow, caught breath, slowed tempo, broken sentence). Direct 0.0 -> 0.6 is allowed only with a TRIGGER: the name of the dead said aloud, the photo, the verdict, the body identification, a question about the last day.
- Decay: after T >= 0.6 the next three lines of that person stay at T >= 0.3 even if the topic is neutral (people do not go from sobbing to plain in one sentence). Return to T 0 takes at least 3 lines or a scene break with a pause >= 2 s.
- Outbursts (anger, shout) decay at most -0.3 A per line, and leave residue: the next line is lower in tempo, with a drop in level (shame, exhaustion).
- Laughter after the death (G >= floor): only as "wrong" laughter (nervous, bitter, a memory told) and always with a G-carrying line within 2 lines. Never `joyful`.
- Interlocutor effect: a high-T partner raises the other character's `control` effort (father steadier, `<deliberate speed=0.8>` is good), arousal of the listener may rise by at most +0.15 per partner line.
- Triggers table per scene is written by the SCREENPLAY writer (`trigger: name_said | photo | verdict | memory`), the performance pass may only use it.

### 1.3 Per-line `state` record (the performance pass must fill it)

```
{"line": 42, "role": "مادر", "phase": "after_death",
 "in":  {"G":0.7,"A":0.3,"V":-0.6,"T":0.3,"C":0.4,"W":0.5},
 "trigger": "name_said" | null,
 "out": {"G":0.7,"A":0.3,"V":-0.7,"T":0.6,"C":0.3,"W":0.5},
 "intent": "holds back, fails on the name",
 "mask": null | "professional" | "polite_smile"}
```
`in` of a line = `out` of that role's previous line (code copies it; the model may not rewrite it). The model fills `out`, trigger and intent; code derives the deliveries (table 1.5) from `out`. This removes the freedom that produced the flips.

### 1.4 Entering and leaving scenes
- Scene entry for a character = the state the character had when last heard, moved by time passed (hours: decay T by 0.3, G unchanged; days: T 0.1, A 0.1) and by the first trigger of the scene. Writer states "since last scene" in the scene card.
- Scene exit: the last line must end at a state the next scene of that character can start from; if the next scene is days later, a narrator or sound bridge is not needed for the state, the first line just starts lower in T.
- Before-death scenes of living victims (Sara in scene 3): V 0.5..0.8, A baseline +0.15, no G. After a flashback, characters with G > 0 return with their pre-flashback state; the voice "reaches back into" the past only through the recording (mid-conversation fade-in, owner point 5).

### 1.5 State to delivery mapping (replaces free choice among 15 markers) [O]
| out state | marker, tempo (relative to the character's base rate) |
|---|---|
| G>=0.5, T<0.3, control high | `grief` / `deliberate`, 0.88-0.92, level -1 dB, gaps 0.4-0.6 s, no laugh sounds |
| G>=0.5, T 0.3-0.6 | `grief` + tag `[sadly, voice trembling]` [M], 0.82-0.88, swallow before the line, broken sentence ("حالا من—") |
| T>=0.6 | `crying` tag (see 3.4), 0.8-0.85, a sob sound only at the end of a line |
| anger on top of G | `angry` speed <=1.05 (not 1.12: grief anger is tight and low, not fast), level +1 dB |
| professional mask (police, doctor) | `deliberate`, 0.9-0.95, G shows as longer gaps only |
| before_death, V>0.4 | `joyful`/`neutral` 1.03-1.08, gaps 0.08-0.12 |

The existing `joyful` speed 1.12 and `pressed` 1.2 in config are too far from neutral for a conversation partner continuity; I recommend capping the per-line speed jump between consecutive lines of one person to 0.12 (a ratio that catches the flip in Test 1, see section 5).

## 2. Character by situation and relationship (point b)

### 2.1 Talkative vs reticent must be a scene mechanic [O; turn-taking norms from Stivers 2009 and Levinson: gaps ~200 ms, overlaps usually <100 ms]
Profile trait `conversational_dominance` d (0..1) and `talkativeness` t. For a scene with a talkative character S:
- Turn share of S >= 0.55 of the words of the scene, S's turns average 3-6 sentences / 40-90 words, the others' turns 1 sentence / 3-10 words (owner: "one sentence, she answers ten").
- At least 2 FAILED interruption attempts of others (`failed_interruption`, text ends in "—", S continues without a gap: gap_before <= 0.05, overlap tolerated up to 0.15 s). The existing InteractionType values already exist; the writer must use them.
- S never reacts to the content of the interruption in its first words (it overrides it) and uses chains with "و" / "آخه" / "یعنی" and topic jumps.
Reticent character: <=1 sentence per turn, gaps 0.5-1.0 s before the answer, 'hm' backchannel (sound, not a word), uses the partner's words back. Test 1 scene 3 says "من ساکت" by words only; in my reading no sentence is longer than 14 words, so Sara talks as much as the others (turn share in the scene ~ 0.33): the trait is told, not shown.

### 2.2 Register by relation (owner point 8) [O]
Fields per character PAIR in the scene card: `power` (up/equal/down), `intimacy` (0..1), `attraction` (0..1), `formality` (0..1 from setting).
- formality -> text: court/police interview 0.8-1.0: full forms ("می‌فرمایید", "اجازه بفرمایید"), no contractions, titles; friends 0.1-0.3: colloquial contractions, slang, cut sentences. Writer rule: a spoken word list per formality level, a checker compares to a lexicon (own, to be built by the language expert).
- intimacy/attraction -> voice (not text): level -1..-2 dB, gap_before +0.1 s, tempo -5 %, `@close`/`@intimate` perspective, stability lower, more breath (breath_in at the start), the name used more often and softer. Attraction shows in the first line toward the person: a half-beat of delay and a drop in pitch, not a laugh. 
- authority/power: the lower-power person shortens sentences and adds honorifics; the higher-power person lengthens gaps (silence as power).
- age/class: young: faster 1.05-1.10, more fillers ("یعنی", "آخه"), slang; old: 0.88-0.95, longer words, proverbs, fewer fillers but longer pauses; class markers by lexicon. Tempo numbers are own start values [O]; the literature only supports "slower for sadness and low arousal" [S].
- Forms of address: name to name in every scene where the name is allowed (owner 6) and role/title where the Poirot rule forbids; counted by a checker.

## 3. How to realise it with ElevenLabs (point c)

### 3.1 What I measured today [M] (voice Amitis, eleven_v4, fa, seed 7, one sentence of 47 characters; metrics from my own autocorrelation F0 and RMS; script in the scratchpad `vd_test.py`, files in `scratchpad/vd/`)

| variant | dur s | median F0 Hz | F0 range st (p10-p90) | RMS dB |
|---|---|---|---|---|
| plain | 4.64 | 197.5 | 7.8 | -16.9 |
| plain, seed 2 | 4.80 | 197.5 | 6.5 | -17.5 |
| previous_text grief | 4.72 | 200.0 | 8.0 | -16.8 |
| previous_text joyful | 4.64 | 197.5 | 8.5 | -15.8 |
| `[crying]` + text | 4.80 | 244.3 | 7.1 | -17.6 |
| `[sadly, voice trembling]` | 4.96 | 222.2 | 4.5 | -20.0 |
| stability 0.15 | 4.88 | 192.8 | 7.0 | -16.9 |
| stability 0.9 | 4.80 | 192.8 | 6.5 | -16.9 |
| "..." between clauses | 5.92 | 192.8 | 5.5 | -17.6 |

Reading (single samples, noise between seeds is about 1 st range and 0.6 dB, so differences below that mean nothing):
1. `previous_text` of a grief line does NOT make the next line sadder; of a joyful line it made it about 1 dB louder only. Emotional continuity cannot be bought through previous_text. It is useful for prosodic joining only.
2. Stability 0.15 vs 0.9 changed nothing measurable (agrees with the design note: stability/style/speed do not act on fa v4 in a way I can measure).
3. Tags DO change the voice: `[crying]` raised median F0 by about 3.5 semitones (a tense, higher voice, plausibly "crying" but I cannot hear whether it is crying or only strained); a free-form English tag `[sadly, voice trembling]` made it +2 st higher, 3 dB quieter, with a much narrower range (4.5 st): quiet, narrow, sad-sounding. Free-form tags work as direction as the docs say [S, ElevenLabs v3 prompting].
4. Ellipses add about 1.2 s over 3 clauses (0.4 s each): cheap, reliable pause tool [M, in line with docs].
Cost: 9 calls, 47-72 characters each (about 500 characters). Calculated at most 0.15 EUR (not read from the account; the per-character price is an assumption), measured 0. Remaining budget unused.

### 3.2 Control ranking (what really works)
1. Text itself: punctuation, ellipsis, dashes, broken sentences, fillers, line length (works [M]).
2. Free-form bracket tags with state words (works, changes pitch, level, range [M]). Combine tag words from the state, e.g. `[quiet, voice trembling]`, `[tight, restrained anger]`. Stronger than the 15 fixed markers; tags are not spoken [design note].
3. Our own post-processing: time stretch per segment, level, a gentle EQ (e.g. -2 dB at 4-8 kHz for grief, a touch of low-shelf for intimacy), gap lengths.
4. Voice choice per character state (a quieter, more intimate Voice Library voice for before-death scenes is a legit lever).
5. Not working for fa v4 [M or design note]: speed, stability, style, previous_text for emotion.

### 3.3 Carrying emotion between lines [O, because the API does not]
Since the model has no emotional memory, WE carry it: the same tag vocabulary for the whole stretch of a state (the mother keeps `[quiet, voice thick with grief]` in all her after-death lines, not only in the line where she cries), same seed per role per scene (stable timbre; measured seed noise is small), the same level and EQ offset per state in code, and the transition lines (ramp lines) carry an intermediate tag (`[thick voice]`) so that the pitch/level path is monotone. Metric: F0 median and level per role per line should move smoothly (section 6).

### 3.4 Crying and laughing while speaking
- Crying: no model does it in the same take as plain speech reliably [O, supported by "consistency across regenerations is lower than for standard tags", ElevenLabs/runware guides]. Workaround stack: a `[crying]`-style tag on the words (lifts pitch, measured), plus fillers of breaking ("من... من—"), plus a sob/sniff sound layer from the sound API 0.2-0.4 s BEFORE the line or in the gap after a clause, never mixed on top of words, gain -8 dB. Write the sound as a prefix to the line, quiet, so it reads as breath. At T<0.6 use no sob sound at all (thick voice by tag and tempo is enough).
- Laughing while speaking: do not try to speak laughter; split: a clause, a laugh sound in the gap (overlap 0.25 s as now), a clause. A written «هه هه» is voiced [design note], keep as a sparse accent for a character who laughs.
- Effort/strain speech: short bursts, breath sound between, tempo 0.88, tag `[out of breath]`; ASR cannot judge it.
- Interruptions: the cut-off word with "—" plus the next speaker's start overlapping 0.1-0.15 s in the timeline (code), the interrupted voice faded by 40 ms.

### 3.5 Impossible and workarounds
- Gradual intensity ramp inside one take: impossible. Workaround: segments with stepped tags (3 segments: thick -> trembling -> broken), crossfade 15 ms (exists), level ramp in code.
- Same voice with different "rooms": voices have baked-in room sound, which is owner point 11. Workaround [O, not tested]: put every voice through a room-noise-free chain (gate -50 dB, mild denoise, high-pass 80 Hz), then one common early reflection set and one common room tone per scene; the audible "different room" often comes from different low-end and reverb tails baked in, a spectral match (EQ to a common long-term average per scene) helps. Belongs to the sound expert.
- Precise emotional control for 8 Persian voices: voices differ in how much a tag changes them; test each cast voice once with the table in 3.1 and store per-voice tag strength (a calibration table, 10 short calls per voice, ~1 EUR for the cast) [O].

## 4. Pace by character and situation (point d)

Sourced: sadness = lower pitch, slow rate, more silence, lower energy (Juslin/Laukka via Pell 2009; Yildirim 2004; Greek spontaneous speech corpus). Counter-caution: an Estonian corpus found only 16.6 vs 16.9 sounds/s, so do not exaggerate; a cross-language study found speakers differ in whether they slow down at all. Turn gaps: median about 200 ms across languages, overlap mostly <100 ms (Stivers et al. 2009; Heldner/Edlund median 100 ms): my gaps below are slower than ordinary talk on purpose for drama.

Own start values (multiply the voice's measured natural words per second, not a fixed number):
| situation | tempo | gap before | notes |
|---|---|---|---|
| neutral baseline | 1.0 | 0.15-0.25 s | |
| relaxed past, young talkative | 1.05-1.10 | 0.05-0.12 | overlaps allowed |
| grief, controlled | 0.88-0.92 | 0.4-0.6 | |
| grief with tears | 0.80-0.86 | 0.5-0.9 + sob/breath | |
| anger under grief | 0.95-1.05 | 0.1-0.2 | tight, not fast |
| professional informing next of kin | 0.85-0.92 | 0.5-0.8 | slow, plain words |
| interrogation, authority | 0.92-1.0 | 0.4-0.8 | silence as pressure |
| intimate/attracted | 0.93-0.97 | 0.2-0.35 | |
| old person | 0.9-0.95 | | |
Per-role variance rule: the standard deviation of the relative tempo of one role across the drama must be >= 0.05 and the means of two roles in the same scene must differ by >= 0.04 unless they are in synchrony on purpose (shared grief).

## 5. Critique of Test 1 with line examples (point e)

Owner point 2 (flips):
- Scene 4 mother: `<grief>خونه با صداش پر می‌شد.` -> `<crying>حالا من—` in the SAME line, then `<crying>نه… فقط…` and `<grief speed=0.75><swallow>من شکستم.`: three marker switches inside four lines, with a cry that has no ramp. In my model: T 0.3 on the grief line, ramp 0.45 on the second, break only at "حالا من—" as a trigger (the name said by father or a question), not as a marker flip.
- Scene 6 mother: `<deliberate>بشینین… <unsure>ام... جواب آزمایش اومده؟` -> `<grief>سارا… <swallow>اسمش رو می‌گین، <crying>ولی من هنوز…` three markers in 13 words. Better: keep one state per line (G 0.7, T 0.3 -> 0.5), break at the end of the line only.
- Father scene 6: `<unsure>` -> `<pressed speed=1.08>` in one line: pressed is fast and bright, wrong for a father about to hear the DNA result; the fear should be slower and quieter. The speed jump 0.84 -> 1.2 relative to unsure -> pressed is the largest in the file; my rule (cap 0.12 per consecutive lines) would reject it.
Owner point 3:
- Scene 3: the writer put "I'm quiet, go ahead / why aren't you saying anything" for Sara, so the idea is there, but the others' lines are 6-9 words and Sara's 5-8: no domination, no failed interruption; the narrator then says "38 years old, mother of two", which tells instead of shows. Needed: Sara 60+ words in a run, the mother "منتظرم—" failing twice.
Owner point 8:
- Father (old) and mother (warm, quick-tempered) speak in the same colloquial register as the young officer ("نمی‌خوایم دوباره—"). The detective's `<deliberate speed=0.8>` "...مال سارا میهیوئه" is right (slow, plain, bad news) and is the best line in the excerpt; the same detective uses `<sure speed=1.02>` in the field where it is correct.
Owner point 9:
- Scene 3 (past) uses `<joyful>`, `<laughing><chuckle>` for Sara AND mother: fine for the past by itself, but the same mother is `<joyful speed=1.02>` while the father's `<neutral speed=0.92>`; no relaxed past vs grief present contrast in tempo: both drift in the same range. The Facebook-photo father line in the owner's example was `joyful` under after-death state: my floor rule (`grief_floor` 0.6, joyful forbidden when G >= 0.4) would make that impossible.
- Scene 1-2 officers and the detective carry no grief at all, which is right for professionals, but there is no shared "heaviness" at the bone find either: hold G 0.1 by slower `deliberate` rather than `neutral`.

## 6. Measurable QA (point f)

Code can check these from the per-line state record and the finished takes:
1. State chain: `in == previous out` for the role; steps within limits of 1.2; crying ramp rule; decay rule; `grief_floor` respected, forbidden markers (`joyful`, `laughing`, `pressed`) when G >= 0.4 (hard fail).
2. Marker flips per line: at most 2 deliveries per line, and none of the pair (grief|crying) <-> (neutral|joyful) inside 3 consecutive lines of one role.
3. Tempo continuity: per role relative tempo difference between consecutive lines <= 0.12 (warn) / 0.2 (fail); level difference <= 3 dB without a trigger.
4. Measured F0 median per role and line: step between consecutive lines <= 3 semitones unless trigger; F0 range 90-10 percentile per line (my cheap autocorrelation tracker in `vd_test.py`, or parselmouth; add a dependency only if the owner agrees).
5. Turn share: talkative character (dominance >= 0.7) share of words in its scene >= 0.5 and median turn words >= 3x the others; reticent <= 0.2; count of failed interruptions >= 2.
6. Register: formality lexicon hit rate per scene vs target level; vocatives per scene; name rule (Poirot) from the plan.
7. Grief share: number of lines of close family after the death with G >= 0.5 per scene >= 90 %.
8. Sound layer: sob/sniff sounds only at T >= 0.5 and never above -8 dB relative to speech; no body sound over speech.
9. Past vs present contrast: mean relative tempo of past scenes >= present scenes + 0.04 for the same role, mean level +1 dB (owner point 5).
10. Listener proxy (existing audio-listener model, non-gating): "does the voice sound sad" per line for G >= 0.5 lines; trust only as an alarm.

## 7. Agent role description (owner point 10, short)

A "Director of Performance" runs BEFORE the writer finishes the performance pass: it reads the scene cards, assigns per scene the state records for all characters (arcs, triggers, entry and exit states, relationship fields), and only then the performance writer realises lines with the derived deliveries. Code then validates (section 6). One director pass per drama with a tight JSON schema is cheaper than checking afterwards (owner's point).

## 8. Open questions for the other experts
- Dramaturg/scene designer: can scene cards carry `trigger` events, `since_last_scene` text, and merged scenes so that crying has a place and a ramp (the father/photo scene merged into a family conversation)?
- Persian language expert: formality and age lexicons, fillers beyond the 5 in config, how the verbal register "فارسی گفتاری" differs by age and class; are Persian sob/hesitation spellings expressed by a safe set?
- Sound designer: how to make 8 voices share one room (spectral match, noise gate), how loud a sob layer may be, music cues for time change and fade-in mid-conversation.
- Pipeline/engineer: can `performed.txt` carry the state record as a block, with the derived deliveries stored in the performance record, and can the performer take free-form tags per segment from the state (not only the 15 markers)?
- Everyone: scene intros (point 1, 4, 6): does a scene need 2-3 ambient lines of background chatter BEFORE the first plot line, voiced by extras, to introduce place and people?

## 9. Risks
- My measurements are one sentence, one voice, one seed; a tag changing F0 does not prove "crying". Needs the owner's ears and a per-voice calibration.
- Free-form tags may be spoken in some voices or ignored by others; check by ASR for leaked English words after the first real run.
- Too strict state rules can make everyone uniformly sad and monotone (a monotone-grief risk); keep variance rules (section 4) and masks.
- More segments per line (ramp steps) raise cost and joins; ElevenLabs cost per character unchanged, but calibration and retakes cost money.
- Tempo and gap numbers are own start values, not sourced; the grief-speech literature is acted/read speech and does not isolate grief.
- A director agent adds a writer-quality dependency: a wrong state plan gives consistently wrong performance; keep a human-readable state table in the review UI.

## Sources
- Pell et al. 2009 (summarising Juslin & Laukka meta-analysis: sadness low pitch, slow rate): https://www.mcgill.ca/pell_lab/files/pell_lab/pell_paulmann_dara_alasseri__kotz_2009_0.pdf
- Yildirim et al. 2004 (RMS, inter-word silence and rate distinguish sadness): https://msp.utdallas.edu/publications/Yildirim_2004.pdf
- Greek and Estonian corpora via the search summary, Mandarin/Dutch cross-language study: https://www.jbe-platform.com/content/books/9789027270740-pbns.241.14kot , https://pmc.ncbi.nlm.nih.gov/articles/PMC7093353
- Stivers et al. 2009, universals in turn-taking: https://pubmed.ncbi.nlm.nih.gov/19553212/ ; Levinson 2016 / Heldner & Edlund 2010 via https://pmc.ncbi.nlm.nih.gov/articles/PMC4464110
- ElevenLabs v3/v4 prompting (tags, tags work where voice trained, explicit tags more predictable than context): https://elevenlabs.io/docs/best-practices/prompting/eleven-v3 ; tags blog https://elevenlabs.io/blog/v3-audiotags ; guide on low consistency and stability https://runware.ai/docs/models/elevenlabs-v3/guides/directing-with-audio-tags
- Repo: docs/audiodrama_performance.md, config/parameters/audiodrama.json, Desktop test file of Test 1.
Not found: a study isolating grief speech; ElevenLabs documentation on previous_text for emotion (my test shows no effect); a rule for seed and emotional carry-over.
