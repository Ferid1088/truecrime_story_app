# Multi-perspective pilots: Persian Test 1-2, English Test 1 (2026-12-07/08)

Spec: `multiperspective_spec.md`. All pieces are tests of case 448 made through the app (plan, text, owner critic and the story inspector, performance, voices, mix, listener, measurements); nothing is approved for the owner. Desktop files are named `Fall 448 - Hoerspiel 5 Minuten (...)`.

## Plain verdict
The mode exists and runs end to end in Persian and English, and the owner's five complaints each have a generic mechanism and a measurement. The STORY is still not good: very few character turns (Test 2: 13 lines, 4 character turns), long narrator paragraphs and read-out dates in Test 1/2, the critic left 11-17 hard findings in each pilot (the pieces were voiced with `--allow-critic-open`), and nothing here proves that a listener would find it engaging. Whether the cassette noise is gone only the owner's ear can say.

## What the mode is (generic, no case words)
`--mode multiperspective` on the plan and text scripts; the drama mode is unchanged. A central narrator (Bill) tells the story and hands over briefly to characters as first-person narrators; they do not talk to each other. Reused: Director, DramaWriter, the dialogue checker's craft rules, the owner critic, performance and state chain, spaces, sounds, music, matching, QA. New: `perspective.py` (inspector checks), `perspective_card.md` and `director_perspective.md` (prompts), a mode block in `owner_critic.md`, `perspective` config, 10 lessons.

Inspector checks (code): narrator share of the words between 0.3 and 0.8, a narrator speech of at most 60 words, no month name read out, characters speak at most 70 words per turn and at least 6, no more than 2 character turns in a row, no strict narrator-character-narrator pattern longer than 6 turns, at most 3 voices per card, characters do not ask questions, the narrator names a voice before its first turn (audio-first), every person of a card speaks, at least 2 turns in a card of 150 words or more; plan: `two_voices` for segments of 200 words or more (a recorded warning when the Director cannot meet it). Critic questions: needless_switch, monologue, artificial_conversation, identity, too_many_voices, unsupported_knowledge, premature, over_theatrical, narrator_balance, audio_only, misleading_audio, hesitation, self_repeat.

## Owner points on the pilot (before = Test 1, after = Test 2/3)
| point | before | change | after |
|---|---|---|---|
| 1 hiss like a cassette | master pauses -59.6 dBFS in 4-16 kHz; layers: room tone -68.2, beds -57.5, music -84.1, voices -36.2; the listener model heard no hiss in any of 10 layer variants | noise report and QA check (`checks.max_pause_hf_dbfs` -62), room tone -62 dBFS and low-passed at 3 kHz, beds low-passed at 6 kHz, spots at 7 kHz, no `cassette/hiss/lo-fi` words in bed or music prompts | Test 2 -63.4 dBFS (pass); English -62.6 (pass). A sniffing spot raised the pauses to -58.2 in one mix and was flagged: breath and rustle spots are the best suspect, not proven. The owner's sound is NOT proven gone |
| 2 mother repeats herself | none checked | `self_repeats` (a word at most 2 times in a row, at most 3 per scene, a two-word phrase at most 2, same opener in at most half the lines), `grief_loops` (a turn that only repeats a feeling word), critic question, 2 lessons | the checks flag the Test 2 mother turn («دخترم» 4 times, 9 distinct of 16 words); Test 2 was written before the tightening |
| 3 speed | speech 2.01 words per second | `performance.language_tempo.fa` 1.15 on every take (pitch kept), `speed_floor` 1.0 (no slow-downs), `speed_cap` 1.45; owner changes the factor in config and reruns the voice stage (cached takes, no new voice cost) | 2.44 words per second (also from removing the slow-downs); intelligibility not separately measured |
| 4 long silences | 7.3, 8.1, 7.3, 10.3 s between scenes | `mix.max_scene_gap_s` 1.0 (2.5 for jumps and act ends), QA `long_scene_gap` | all within the caps; the cap scales the recipe's silence and bed lead |
| 5 more music | theme, jumps, closing, one peak: a few percent of the runtime | underscore of the scene motif up to 40 s per scene (bridges too), stinger at reveals, cue limit 14 per 5 min, music share as a report metric | Test 2: 57.8 % of the runtime (179 of 310 s), music under speech about -26 LU; English 41 %. A first try without the cap was 99 % |
| fillers for characters (owner note) | none (the filler check skipped short turns) | `perspective.filler_min_words` 15, critic question `hesitation`, 2 lessons, per-character report row, case-insensitive filler pattern | Test 2: witness 1 of 1 lines, officer 0 of 2, mother 0 of 1; English: dog walker 1 of 1, mother 1 of 1, officer 0 of 3 |

## Pilot against the spec's criteria
| criterion | Test 2 (fa) | English |
|---|---|---|
| central narrator as backbone | yes, 71 % of the words | 73 % |
| characters as first-person narrators, not a dialogue | yes (no questions between them) | yes |
| dynamic handovers, not mechanical | weak: few turns, mostly narrator-voice-narrator | same |
| selective voices | witness, search officer (returns in scene 5), mother | dog walker, search officer, mother |
| audio-first identification | narrator names the role before each first turn (code-checked) | same |
| narrator-only stretch | yes (a bridge card and the opening) | yes |
| important revelation | the identification scene | same |
| avoid long narrator paragraphs and dates | NOT met in Test 1/2/English (a narrator paragraph over 100 words; a date read out); the new checks refuse both and a Test 3 under the new checks was started and CANCELLED by the owner (Persian stops; English is the path; other languages derive from English), so no text exists that was written under them | not met; 8 findings from the new checks on the old text |
| emotional variation | mother's grief, witness unease, officer controlled | similar |
| authentic vs reconstructed | no authentic audio exists; a disclosure line is the first sentence; critic question `misleading_audio` | same |
| factual reliability | anchors from the plan; the critic checks unsupported knowledge | same |

## Honest open points
- Critic: it does not converge on its own; each pilot ended with open hard findings that are recorded, not repaired (11-17).
- Persian text still sounds partly written; the native layer is a draft.
- The performance variety rules (distances, delivery runs) can end as recorded open findings.
- `two_voices` and the wish for more turns depend on what the Director delivers; a story with few characters in the sources gives few voices.

## Test 3 (Persian): cancelled
Test 3 was meant to rerun the Persian pilot under the tightened checks (narrator speech length, dates, two voices, grief loops, repetition). The plan passed; its dialogue stage twice failed on a writer slip (a read-out month, a person speaking twice in a row) and the owner then stopped Persian work. No Test 3 file exists. Everything said above about those checks rests on unit tests and on flagging the old texts, not on a new piece.

## The English path (what matters now)
English pilot: `~/Desktop/Fall 448 - Hoerspiel 5 Minuten (Multiperspektive Englisch Test 1).mp3` / `.txt` / `.json` (324 s, 3 cards). Measured: master -20.2 LUFS, true peak -2.4 dBTP, hiss band in pauses -62.6 dBFS (pass, by 0.6 dB), music 41 % of the runtime, narrator 73 % of the words; fillers dog walker 1 of 1 lines, mother 1 of 1, search officer 0 of 3. Open: monotone speed (0.051 against 0.06), and 8 findings of the checks added after the text was written (a narrator speech over 60 words, a read-out date such as "the second of April, twenty twenty-four", too few turns). The English text was not rewritten under them. English voices are premade voices (Daniel, Brian, Matilda, Lily, Clyde, Charlie, ...), never heard by a person; the English native layer is a draft; the tempo is 1.0.

## Tests
Full audiodrama suite (`tests/test_audiodrama_*.py`): 382 tests; the run before the last three test updates had 379 passed and 3 failed, all three were tests of the old state, not of faults: German now has its own voice block and voice pool (the tests used German as the language without one; they use Italian), and the matching test's fixture was built around the old room-tone level (-55 dBFS, plain pink): with the new quieter, rolled-off room tone (-62 dBFS) the fixture's voice-to-voice spread is no longer inside its thresholds, so the fixture keeps the old floor. The three updated files pass (60 tests); I did not rerun the whole suite once more after those edits. `check_case_specifics` and the secret scan are clean.
