# Master design: the Persian audio drama, version 2 (2026-12-06)

Basis: the owner's 11 points (`owner_feedback_test1.md`), the six expert opinions (01 to 06) and the cross-review `00a_cross_review.md` (decisions D-numbers below are its section B numbers). Labels: [S] sourced, [M] measured, [J] judgement (start value, tune by ear). Nobody on this machine can hear: every "sounds right" is unproven until the owner listens.

## 1. Principles

1. **Plan first, write second.** Errors in who/where/when/feeling are cheap in a card and expensive in a script. One Director agent owns the plan; the writer and the performer work inside it (D16).
2. **Show, do not tell.** Place by sound, then one spoken anchor; trait by behaviour; time by music and fades; feeling by a state that persists.
3. **Fewer, longer, prepared scenes.** A scene is one place, one time layer, one want, one turn (D2), and it must carry new information or a dramatic change.
3a. **Length is soft (owner decision, binding).** `drama.target_minutes` 30 is a soft target: the drama may run longer when the scenes need it; no gate refuses by total length or word target (only a warning). Padding is forbidden, and so is redundancy: no fact told twice across scenes or narrator, no narrator re-telling a scene just played, no filler scene. Clarity of the story for the listener comes first.
4. **Truth before drama.** Every card carries fact anchors; invention is `colour` or `procedure` only (D9, D12, D35).
5. **One room.** All voices of a scene pass one matching chain and sit in one room (D26).
6. **No silent fallback.** A failed or refused step stops the stage and alarms (project rule).

## 2. Pipeline (ordered; owner = agent or code; cost class)

| # | Step | Owner | Input -> output | Gate |
|---|---|---|---|---|
| 1 | Source | code `source.py` | approved plan + English final + (owner-approved) court remarks -> `CaseSource` | English final passed its quality gate |
| 2 | Cast plan | Director (gpt-6.1-sol) | source -> `cast_plan.json` | check 3 |
| 3 | Scene cards | Director | source + cast plan -> `scene_cards.json` (A/B/C tiers, anchors, intro plan, state arcs, sound plan, time layers) | check 3 |
| 4 | Plan review | code, then Sonnet | cards -> findings, at most 2 fix rounds back to the Director | zero hard findings |
| 5 | Dialogue per card | Sol writer | one card + previous card's exit states -> scene text with markup | checks 5 |
| 6 | Performance pass | Sol writer, then Sonnet pass | scene text + card -> segments, state records, fillers, sounds, perspectives | checks 6 |
| 7 | Native review | Sonnet | text -> line ids and corrections only | zero hard findings |
| 8 | Voices | code + ElevenLabs | segments -> dry takes (per-role seed, tags from state) | ASR, cap |
| 9 | Voice matching | code (local) | dry takes -> matched takes (hash in fingerprint) | metrics 9 |
| 10 | Sound staging | code + ElevenLabs sound/music (library) | cards -> beds, spots, walla, motifs, transitions | levels 10 |
| 11 | Mix | code `mixer.py` | matched takes + staging -> master, true-peak limited | -20 LUFS, -1.5 dBTP |
| 12 | QA metrics | code | takes, mix -> report | thresholds in 11 |
| 13 | Owner review | owner | Persian listening list; approval of the shared pictures stays as is | owner |

Existing owner gates stay (Persian voice review, case-level visual approval). No step starts a paid call when `spent_eur >= cap_eur`.

## 3. Cast plan (step 2)

`cast_plan.json`, one row per role:
`role` (a title or relation, never an invented personal name), `name_status` (`never`, `from_act:actN`, `allowed`), `kind` (`major`/`minor`/`walla`), `first_scene`, `introduction` {`method` M1..M5, `introducing_line` (the exact Persian words someone else says), `introduced_by`}, `reinforcements` (a title or name again within 4 lines and in the next scene), `voice_type` (gender, age band, register), `age_words` (the E3 vocabulary class), `verbal_tic`, `address_forms` (how this role addresses each other role), `grief_class`, `traits` (BehaviorProfile numbers incl. `conversational_dominance`, `hesitation_behavior`), `trait_demo` (a situation that shows the trait, e.g. "talks ten sentences to the others' one").

Introduction methods (E1 B1, E3 b): M1 title said by another («جناب کارآگاه»), M2 self-introduction («من کارآگاه پروندهٔ دخترتونم»), M3 group introduction, M4 name said by the other speaker within 3 turns and repeated 2-3 times per scene, M5 role by function (usher «همه برپا»). Rule: the first appearance gets a name or title within the voice's first 3 turns, said by someone else unless M2 [J].

Casting allocator (D29, code, deterministic): maps roles to voices of the language pool with hard rules (gender, age, never one voice in two roles of one scene, minor-role reuse only, narrator Bill never reused) and prints unresolved roles instead of guessing. Config `casting.*`.

Poirot rule (owner note): victim by name from act 2, culprits from act 6; before that roles only, in dialogue, walla, role names, sound descriptions and scene titles.

## 4. Scene cards (step 3)

Algorithm (E6 2.2, E1 A3): per plan beat extract anchors (English-final sentence ids; remark paragraph numbers), loops opened/answered, persons present, place, time layer, weight. Tier **A** play in full (a beat that opens or answers a plan loop, with people who were present), **B** merge into the neighbour with the same place or people, **C** narrator, one sentence of at most 12 s (dates, press errors, counts, legal terms). A merge never moves a fact across its reveal act. Minutes are allotted by weight and fit softly to `target_minutes` (a drama over target is a warning, never a refusal); the 75 s floor is a warning that a scene may be too thin, the hard rule is that a played scene carries at least one new anchored fact or a state change. Merge or drop when: under 10 turns and no new fact that changes someone's state; the beat is a fact about the world (a post, a news error), not a human exchange; two adjacent scenes have the same people in the same state (D13). Case 448 examples: the Facebook photo and the Evening Standard's age error are tier C or the last 20 s of a family scene; the "image expert" scene is not generated at all.

Card fields (all required unless "optional"):
`id, act, tier, function, location, space, time_layer (present|past), date_said_aloud (optional), characters (max 4 speaking), listening_point, ambience {bed_id, spots (3), recurring_sound}, entry_walla (2-4 lines, speaker role, text, perspective), place_anchor (the line that names the place or job, by role, in the first 3 turns), per character: first_appearance, introduction, entry_state, peak, trigger, exit_state, grief_class, register, relationship {to, power, intimacy, attraction, formality}, trait_demo (optional), want, obstacle, turning_point, ending_type (button|fade_under|hand_off|cliff), transition_in, transition_out, words_target, anchors [{id, claim, class: sourced|procedure|colour}], withhold, since_last_scene (text), movements (court: 3)`.

Length by function (E1 A2, seconds/words): hook 60-100/150-250; establishing a workplace or home 70-120/180-300; questioning or confrontation 90-180/250-450; evidence or reveal 60-120/150-300; court 150-300/400-800 in three movements; bridge 10-25 [J].

The writer sees ONE card plus the previous card's exit states; the cards are binding.

## 5. Plan review (step 4)

Deterministic checks (hard unless "warn"):
1. Hard: speaking voices <= 4, bridge share <= 10 %, every non-bridge scene has at least one new anchor (a fact not yet spoken) or a declared state change, adjacent same-location scenes merged. Warn only: scene under 75 s, under 12 turns or 150 words, over 450 words (not court), total runtime or word count away from `target_minutes`.
2. Every card has an ambience, a place anchor line within 3 turns and `entry_walla` (or a stated reason: phone scenes, silence scenes).
3. Every first appearance has a method and an exact introducing line; walla voices are not in the scene's speaking cast.
4. Exit state of card n and entry of n+1 differ by at most one ladder step per person unless `time_gap` is declared; `grief_class` floor never falls after the death; a past card carries no grief.
5. Every time-layer change has a `transition_type` and motif id; at most one jump per 90 s; narrator date line only for jumps over 7 days, at most 8 words.
6. `withhold` matches the act rules: scan dialogue, walla, role names, sound descriptions for victim and culprit names.
7. Court card: three movements, usher/clerk/judge/prosecutor/counsel roles, no `gavel` unless `court.gavel_allowed`.
8. Each anchor is spoken by a character, not only by the narrator; narrator share <= 0.15 planned.
9. Voice allocation resolves (step 3 allocator) with no conflict.
10. Redundancy (hard): each anchor is first played in exactly one scene; a later mention is a clause of tier C at most; no narrator line whose anchors are all played in the neighbouring scene; no scene without a new anchor; the same fact in two cards' `anchors` fails unless one is marked `callback`.
Sonnet plan review (questions only, cards not text, returns card ids and a corrected field): is the listener prepared (place, people, time) before the first plot line; does any scene change for no reason; is any beat summarised that the listener has a right to hear; is any procedure invented that did not happen; do two voices blur. Anchor verifier (E6 f): per anchor present/contradicted/absent, per new claim supported/colour/unsupported; fail on any contradicted, unsupported or absent anchor, any name before its reveal act, any demeanour of a convicted person, any speaking child.

## 6. Dialogue per card (step 5)

Prompt `prompts/audiodrama/dialogue_card.md` (replaces `act_task.md` + `drama_writer.md` structure; the language-agnostic rules stay, Persian rules in `voices_fa.md`). Inputs: the card, `previous_exit_states`, the register matrix rows for the card, the cast rows. Rules the writer must follow, all checked in code where possible:
- Start in motion (the first line is not exposition); the first speaker differs from the last speaker of the previous scene; first lines carry the place anchor and the introductions of the card.
- Names: characters call each other by name or title in every scene where the card allows (counted: at least 3 vocatives per scene of 100+ words) [J].
- Register matrix (E3 a; E2 2.2): court, police, family, friends, intimate, grief, anger plus grief, past; age words for old (60+), middle, young, child; formality lexicon hit rate per scene; attraction and liking only through delivery and address (shorter lines, softer address), not through text; no Iranian procedure words (D11).
- Talkative role (trait_demo): at least 60 % of the scene's words, median turn at least 3x the others', at least 2 cut-offs of others that the talkative role overrides; the narrator never states the trait; the narrator never states place, who is who, or a feeling.
- Emotion: the arc follows the card (entry, peak at the turning point, exit); each line states the trigger if the card names one; crying never appears without its ramp lines.
- Court (sentencing): `sourced` judge lines keep the remarks' wording in Persian; formal "full forms" only in job words; no first-person verdict "برداشت من" (E3).
- Orthography (E3 e): one spelling per word, ZWNJ, numbers in words, month May «مِی», one transliteration per foreign name from `config` map.
Redundancy after writing (code, then the Sonnet verifier): normalised fact keys per line; a fact (date, number, place, name, event) spoken twice across scenes or by the narrator after a scene played it is a hard finding unless it is a declared callback; a scene whose lines add no anchor not already spoken fails.
Checks: banned book words, «را», report verbs, filler adjacency, Poirot scan, address token per role in the first 3 turns, place word in the first 3 lines, no digits, anchors present (code: anchor keywords; Sonnet verifier after).

## 7. Performance pass (step 6): the state chain

Existing `performance.py` stays the engine (segments, sounds, perspectives). New: **state record per character line**
`{line, role, phase: before_death|after_death, in:{G,T,A,V}, trigger, out:{G,T,A,V}, intent, mask}`; `in` = previous `out` of that role (code copies it); the model fills `out`, `trigger`, `intent`; code derives tags and speeds from `out`.
- G jumps only at the learning trigger; afterwards never below the class floor (close family 0.6, friend 0.4, professional 0.1, stranger 0); before death all G 0 and the past layer lifts V and A by 0.15 (D5, D7).
- Steps per line: |dA| <= 0.25, |dV| <= 0.3, dT <= +0.25 up and -0.15 down; T 0 to 0.6 needs two ramp lines with a physical sign (swallow, caught breath, slower tempo, broken sentence) unless a trigger (name of the dead, photo, verdict, identification, question about the last day) stands in the card; after T >= 0.6 the next three lines stay at T >= 0.3; outbursts decay at most -0.3 A per line; at most one emotional peak per 40 s; laughter after the death only as "wrong" laughter with a grief-carrying line within 2 lines [J, E2].
- Forbidden when G >= 0.4: `joyful`, `laughing`, `pressed` (hard fail). Heaviest light state for the grieving: "gentle". The word "calm" is not used as an instruction (O9).
- State to delivery (E2 1.5, [J]): G >= 0.5 and T < 0.3: `grief` or `deliberate`, tempo 0.88-0.92, -1 dB, gaps 0.4-0.6 s, tag `[quiet, heavy with grief]`; T 0.3-0.6: `grief`, 0.82-0.88, swallow before the line, tag `[sadly, voice trembling]`; T >= 0.6: tag `[crying]`, 0.80-0.85, a sob sound only at the end of a line or in the gap, gain -8 dB, never over words; anger on top of grief: `angry`, speed <= 1.05, +1 dB; professional mask: `deliberate` 0.90-0.95; before death with V > 0.4: `joyful`/`neutral` 1.03-1.08. All in `states.*` config; tags are the same for the whole stretch of a state and role; per-role seed constant per scene; per-voice calibration in P5.
- Past layer: tempo +0.04, level +1 dB, gaps lighter, drier (D7).
- Fillers (D19): `fillers.role_class_per_100` (judge/pathologist 0-1, officer 1-2, call-taker 1, family 4-6, witness under stress 8-12, child 3); none in grief states except broken sentences.
- Interruptions: the cut-off word ends with "—"; next speaker overlaps 0.10-0.15 s; interrupted voice faded 40 ms (existing timings).
Checks (code, from the records): chain integrity (`in` equals previous `out`), step limits, ramp rule, floor, forbidden markers; marker flips (no grief/crying <-> neutral/joyful within 3 lines of a role); tempo difference between consecutive lines of a role <= 0.12 warn / 0.2 fail; per-role tempo sd >= 0.05 and role means in one scene differ >= 0.04 unless in shared grief on purpose; grief share: close-family lines after the death with G >= 0.5 at least 90 % per scene.

## 8. Native review (step 7)

Deterministic first (E3 h list), then Sonnet one pass, questions only: which line sounds translated; is a register out of place for age/setting; is the arc stepwise; does the talkative role dominate by show; is any court form Iranian rather than English. Output: line ids and a corrected line. The reviewer cannot change facts, names, anchors or states.

## 9. Voices (step 8)

Per segment, as now: `eleven_v4`, language `fa`, `previous_text`/`next_text` for joining only (measured: no emotional carry-over). New: the tag text from the state, per-role seed, the same tag for a stretch; walla lines are ordinary short takes. Measured facts to respect [M]: speed/stability/style do not change duration for fa; written fillers are spoken; audio tags are not spoken; `[crying]` raised median F0 by about 3.5 semitones in one sample. ASR check for leaked English tag words after the first run (non-gating alarm that stops the stage if a tag is voiced).

## 10. Voice matching chain (step 9, owner point 11)

Where: between the performer's dry segment take and `Mixer.signal`. Per whole line (not per segment). Order fixed (E5): (0) optional Voice Isolator, off; (1) dereverb (WPE, delay 3, taps 12, iterations 3, fft 1024, hop 256; a switch); (2) per-voice pause-floor expander (threshold 30 dB under the 95th percentile, slope 1:2, max depth 50 dB, smooth 50 ms; never applied to sound-API sounds); (3) tone match: six band levels relative to 1-3 kHz pulled toward the cast mean computed once per cast and cached, clamp +-9 dB, high-pass 80 Hz, weight `1 - keep_character` (default keep 0.3); (4) loudness to -20 LUFS; then the one room (existing IR per space) and the scene bed. Narrator Bill: matched once, stays dry (`narration`). The hash of the matching block and of the original take names the matched take; originals are untouched; the matching hash is part of the version fingerprint. A true-peak limiter after the room (ceiling -1.5 dBTP; today's limiter is sample-peak 0.95, and E5's prototype clipped Hamid at 0 dBFS).
Metrics (per scene, matched takes) [J thresholds]: std of per-line loudness within the cast <= 1 LU; std of pause-floor level (re peak) across voices <= 4 dB, no voice with more than 1 % exact digital zeros; std of each of six bands <= 2 dB (sub-150 Hz and above 10 kHz <= 4.5 dB); ASR words lost not more than 1 % worse than before; true peak <= -1 dBTP; listener-model question "does one voice sound in another place" as a non-gating alarm. The room's decay is shared by construction (one IR), so only the proxy "level 200 ms after a word end" is reported as a trend. A true per-voice RT60 cannot be measured on 7 s clips (E5).

## 11. Sound staging (step 10)

**Location library** (E4 3; one set shared by all cases and languages; cached by prompt hash; model `eleven_text_to_sound_v3`, config key): per location a BED (loop 25 s), 3-5 SPOTS (2-5 s), WALLA (TTS lines + a murmur bed where a crowd belongs), FOLEY tied to speakers. Locations for 448: police office, crime scene (field), family kitchen, mortuary/lab, courtroom (hall murmur bed, heavy door, bench, clerk's call by TTS; gavel only if allowed), street, car, phone (line hiss, ring, click, the far room at -20 dB low-passed 2.5 kHz). Prompt style: action + setting + atmosphere + "no music, no intelligible speech".
**Levels** (E4 6; after loudness normalisation of every file to bed -35, spot -28, music -25 LUFS; voice -20 LUFS): dialogue 0 LU; walla -12..-16; bed -15..-18 plus 3 dB duck under speech; music underscore -10..-14 (sourced minimum 10; BBC final tweak -4 dB); spot peaks -8..-4 dB under the voice peak (gavel/door -2); stings -2..+1; grief drone -32 LUFS under after-death present scenes. Ducking attack 0.4 s, release 0.8 s. The old `bed_gain_db` is replaced by these offsets.
**Entry kit** (E1 A5, E4 3), within the first 15 s: bed fades in 3-5 s before the first voice; one spot in the first 4 s; 2-4 walla lines far/next_room naming the place by use; the place anchor spoken within 3 turns; the first line already in motion. **Ends** by `ending_type`: button, fade_under, hand_off (at most twice per act), cliff (act ends only).
**Transitions** (`transitions` in config; E4 4 with E1 names; durations [J]): `same_time_new_place` (tail 1.5 s, fade 2 s, 0.8 s near-silence, new bed 3 s starting 0.5 s before the first word, one spot); `to_past` (present motif ends, 0.6 s silence, past bed plus past motif fade in 2.5 s inside a running conversation, the first audible line is a reply, first line starts at 40 % level and rises 1.5 s; the narrator may add at most 8 words later); `to_present` (the past voice finishes or is cut mid-conversation, bed and motif fade 3 s, 1.2 s room-tone silence, present sting 2-3 s, new first speaker after 0.5 s); `act_end` (3.0 s tail, bed -6 dB after a heavy line, up to 3.5 s). Silence is room tone at about -45 LUFS, never digital zero.
**Music** (D21, D22): library of identical-descriptor clips: PRESENT-INVESTIGATION (low solo cello, 60 BPM), PAST-ALIVE (fingerpicked guitar and piano, 80 BPM), GRIEF (sustained strings, low pedal), COURT (sparse timpani, low brass), TENSION (pulse, rising pad), STING (3 s, one cello note). Reuse the identical file; never regenerate per case. 4-7 cues per 5 minutes; one sting per time change; one underscore bed of 30-40 s at the most emotional scene; opening theme 15-20 s; closing 10 s.
**Perspective** (E4 7): a seating plan per scene (angles); a mover (door, steps) uses a perspective ramp within the line; the narrator is dry but the bed stays under him; phone with the far room's tone.
**Walla** (D28): written by the Director in the card; class `procedure`; voices not in the speaking cast of the scene.

## 12. Configuration (new keys; defaults from the experts, label)

`drama.target_minutes` 30 (soft target, no upper limit, warn only; owner decision), `scenes.min_s` 75, `scenes.target_s` 120, `scenes.max_s` 300 (all three warn-level), `scenes.bridge_max_share` 0.10, `scenes.min_turns` 12, `scenes.min_words` 150 (warn), `scenes.max_speaking_voices` 4, `scenes.max_words_non_court` 450 (warn), `scenes.max_jump_per_s` 90, `redundancy.enabled` true, `redundancy.callback_allowed` true [J]; `narrator.share_max` 0.15, `narrator.act_share_max` 0.25, `narrator.sentence_max_words` 15, `narrator.date_line_max_words` 8 [J + M]; `states.grief_floor` {close_family 0.6, friend 0.4, professional 0.1, stranger 0} [J]; `states.steps` {dA 0.25, dV 0.3, dT_up 0.25, dT_down 0.15, ramp_lines 2, residue_lines 3, peak_min_gap_s 40} [J]; `states.tags` per state class [J, M for the effect of tags]; `states.forbidden_when_grief` ["joyful","laughing","pressed"], threshold 0.4 [J]; `states.tempo_step_warn` 0.12, `fail` 0.2; `time_layers.past` {tempo_delta 0.04, level_db 1, valence 0.15}; `fillers.role_class_per_100` [J]; `matching.*` as in E5 section 6 with `keep_character` 0.3 [J]; `sound.model` `eleven_text_to_sound_v3` [S]; `sound.reference_lufs` {bed -35, spot -28, music -25} [S]; `sound.levels_lu` as above; `sound.duck` {db 3, attack_s 0.4, release_s 0.8}; `transitions.*`; `court.gavel_allowed` false; `music.cues_per_5_min` {min 4, max 7}; `casting.*`; `mix.true_peak_db` -1.5.

## 13. QA report and acceptance (step 12)

The report lists each metric above with value, threshold, pass/warn/fail, and the line or scene id. Hard fails stop the stage. Additional measured items: scene count and length distribution (no length gate); redundancy findings (repeated fact, scene without a new fact, narrator duplicating a played scene); narrator share; first-15-s kit present per scene (bed audible: layer loudness vs voice within -18..-12 LU, walla present, anchor line); number of vocatives; introductions: every role's first line carries its card's introducing words; digital-zero gaps (none longer than 0.2 s); music level and count per 5 min; time-layer transitions each carry the right transition type; grief share; talkative-share; ASR words lost; tag leaks.


## 14. What no machine can judge (the owner's list)

Whether a scene feels prepared; whether grief sounds like grief and not like strain; whether a sob is a sob; whether the Persian is natural and the register fits age; whether the TTS walla sounds like Persian people; whether the court is recognised without a gavel; whether the past sounds relaxed; whether the music and the time changes are "our style"; whether voices share a room by ear (the metrics show equal levels, floors and tone, not a room); whether the voices are too alike after the match; whether any invented family line is acceptable. The Test 2 listening list names a minute and a question for each.

## 15. Owner decisions (1 is decided; 2-6 open, with recommended defaults)

1. Length: DECIDED by the owner: 30 minutes is the soft target, no hard upper limit, quality and a clean transfer of the story first, no padding, no redundancy. (Not an open question any more.)
2. Gavel: owner asked, English courts have none [not verified here]. Recommended `gavel_allowed` false, recognise the court by usher, door, hush, clerk.
3. Add 2-3 Persian women's voices to "My Voices" (judge, a call-handler, the mother vs the victim). Recommended: yes.
4. Enable the key permission `audio_isolation` for one A/B (about USD 0.15). Recommended: yes, tests only; default chain stays without it.
5. Correct the English final's "30 years" to "29 years and 90 days" through the story pipeline and allow the judiciary remarks as a second source for the court scene. Recommended: yes.
6. Limits for invented family grief (no opinions about culprits, no funeral dialogue, no speaking children, closing label, media-lawyer read). Recommended: accept the limits.
