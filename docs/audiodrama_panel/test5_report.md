# Test 5 report: the first scenes of case 448 (fa) after text quality v4 (2026-12-07)

Files: `~/Desktop/Fall 448 - Hoerspiel 5 Minuten (Test 5).mp3` (520 s = 8.7 min, not 5: whole scenes of acts 1-2 were needed to reach the first act 2 scene) and `.txt` (the performed screenplay). Work folder `data/audiodrama/test5` (earlier plan and text runs in `run1`, `run2`, `run4`, `run7`). A test, nothing here is approved for the owner.

## Plain verdict
Better than Test 4 in structure, NOT good yet. Scene 1 (call, arrival, the find) still plays like a play. Scene 5 (the parents are told the identity; "maybe it is a mistake" is taken from them; the father learns the place of the find is not the place of death) is the first family scene that has an event and a turn, and the press version (the wrong age, "found dead in the field") is now lived by the parents instead of read by a narrator. Scene 2 (the daughter ALIVE, talkative, tea in a kitchen with her mother and father) shows the character by behaviour, but the reviewer model itself rates it "small" (nothing changes for anyone) and it still has about a third of its lines on pouring and cups. Scene 3 (the parents on the phone with the officer) is circular: the mother asks the same question about where her daughter went five times in different words. Scene 4 is still one narrator sentence (a deliberate transition, but a bridge). The three hard reviewer findings left after four repair rounds (scene 2: too little new and too much handling; scene 3: too little new) are exactly scenes 2 and 3 ("too little new, too little changes"); they are not repaired because the card (the plan) is small, not the words. I would not hand scenes 2 and 3 to the owner as plays with a want and a turn.

## What changed (generic, see `text_quality_v4.md`)
Reviewer per-scene answers (what the listener learns, what changes, which lines are only handling) are hard findings and go back to the writer (4 repair rounds); no announced roles between people who know each other; the plan needs want, obstacle and turning point per played card and a played scene in every act; news, press and procedure are dramatised; the plan reviewer and the anchor verifier judge facts, not wording; bridges are plain spoken (no digit, month name, more than one number word, no written-language words); master gain step; realistic filler targets; withheld names in a cast row are repaired by the Director; a repeated source sentence is cut from the later card.

## Plan review (C): passed
`scripts/audiodrama_plan.py --acts 2`: after the Director's fix rounds the deterministic checks passed and the plan reviewer and anchor verifier returned only warnings ("0 fix rounds" in the last run, `plan_review.json`, 9 warnings). Not waived. It took several runs: two failed on deterministic findings after the fix rounds (a withheld name inside a cast row that nobody was told to repair; repeated source sentences), found and fixed generically. A first calibration of the reviewer's new questions (event, played, repeated) as hard made the plan fail for 3 runs in a row on matters of taste; they are now warnings unless a card has no event at all (the program's own checks refuse the real cases).
Cards (acts 1-2): act1-1 the find (350 words planned), act1-2 the daughter alive in the kitchen (past), act1-3 the parents asking the officer where she went, act2-0 narrator bridge, act2-1 the identification told to the parents, act2-2 the post-mortem (not written in this test), act2-3 the father publishes a photo (not written). Acts 3-7 were not planned.

## Before and after (Test 4 against Test 5; measured on the performed screenplays)
| item | Test 4 | Test 5 |
|---|---|---|
| spoken lines / words | 38 / 406 | 69 / 791 |
| longest turn (words) | 21 | 28 |
| question share of the lines | 3 % | 13 % |
| cut-off lines | 3 | 8 |
| fillers per 100 words, all characters | 0.5 | 0.8 |
| fillers per 100 words, dog owner / officer / mother / father | 2.1 / 0.0 / 0.0 / 0.0 | 3.7 / 0.0 / 0.6 / 0.0 |
| "you are the father/mother" announcements | 2 | 0 (check hard; none in the text) |
| scenes whose reviewer gain is "clear" | not asked | 2 of 4 played scenes (act1-1, act2-1); act1-2 and act1-3 "small" |
| lines only about handling objects (reviewer lists) | scene 2 almost all | act1-1 3 of 19, act1-2 about 5 of 14, act1-3 1 |
| a played scene for the press/news facts | none (act 2 never planned) | act2-1 (identification, wrong age, "found in the field") |
| narrator bridge | date, place, 25 days read like a note | "the day after the remains were confirmed human, the police opened a murder inquiry" (plain; still has the written object word «را» and an average of 13 words, two open QA warnings; the new plan check for these was added after this run and is only unit-tested) |
| reviewer hard findings in the finished text | 5 | 3 (scene 2 gain and handling, scene 3 gain) |
| master loudness | -21.4 LUFS (fail) | -20.4 LUFS (pass; true peak -2.0 dBTP) |
| fillers explanation | officers exempted by class | root cause found: the model was told a trait-formula target (2 + 8 x hesitation = 3.2 for a blunt officer) that contradicted its own rule "a blunt officer almost none"; the formula is now 0.5 + 7 x hesitation (officer about 1.5, family about 5), and a person whose target is under 2 per 100 words is not asked for fillers; the officer still has 0.0 (realistic, not "produced"); grieving people are not asked either |

## Measurements of the mix (`measure.json`)
All pass except `music under speech (share of the speech with music beneath)` 0.108 against the limit 0.1 (the calm-staging rule; the piece is longer than Test 4; not changed here). 8 library sounds heard, 7 accepted, 1 rejected (a cup sound not the intended one). Open QA findings: the narrator's written «را» once and the narrator's sentences average 13 words (limit 12).

## Listener model on all 71 takes (`voice_listener.json`)
65 of 71 pass (words same, feeling matches, natural, no glitch). Flagged: L002 and L006 and L008 (dog owner: calm instead of flustered or restless), L026 (father, "joyful" delivery in the kitchen: hesitant), L027 (daughter: calm instead of rushed), L028 (mother: stilted, recited with unnatural pauses). A model's ear is not the owner's ear.

## What to listen for (minute : question)
1. 0:05-0:40: is the call to the police believable (this time the first line is the call itself)? does the officer sound like a person?
2. 0:40-4:00: do the officer's lines (hands, legs, head under the metal sheet) sound like a person working, or like a report?
3. 4:00-6:00 (scene 2): is the daughter's chatter a character (talks over her father) or noise? does the father's unfinished "I want..." make you wait for something? does it have a turn?
4. 6:00-7:30 (scene 3): does the mother's repeated question feel like grief and need, or like a loop?
5. 7:30: one narrator sentence: plain enough?
6. 7:45-8:40 (scene 5): the identification: does "maybe it is a mistake" hurt? is the officer's line "the result came, it is certain" too much like a statement?
7. whole piece: L002, L006, L008, L026, L027, L028 (listener model flagged them).
8. whole piece: is "sir"/"officer" still a tic? does anything sound translated? (the parents' lines in scene 3 and 5 repeat "I'm here" patterns).

## Not proven
Whether any scene "plays like a play with subtext" (only your ear can say; I judge scenes 1 and 5 acceptable (scene 5 was only read by the reviewer model and me, the same way as the rest), scenes 2 and 3 not); whether Persian is natural; that the new rules work in other languages (word lists for announcing, bridges, numbers exist for fa, en, de, es, fr, it, pt, tr, ar but only Persian was run live; the second live case does not exist); that a Director can always give a family scene a real event from sources that offer little (the plan reviewer's own verdict on act1-2 is "small"); that the bridge written-word check and the grieving-person filler exemption pass live (written after the run, unit tests only). Acts 2-2, 2-3 and acts 3-7 were not written or voiced.

## Costs
Booked in the ledger of case 448 since my first call (rows of my stages only, 232 calls): EUR 6.56 of language model calls (dialogue reviewer 1.56, dialogue writer 1.12, Director cards 1.76, anchor verifier 0.66, plan review 0.58, spoken reviewer 0.30, Director cast 0.24, voice listener 0.15, performance 0.09, interaction 0.08, spot placer 0.04). Not booked in the ledger, calculated: Eleven v4 voice 4,809 characters of dry takes plus up to 4 retakes of the mix's fixes (about 5,300 characters at most at EUR 71.5 per million) about EUR 0.38; library sounds of the mix mostly cached, assumed under EUR 0.3 (not verified). Total about EUR 7.3 of the EUR 30 scratch budget (case 448 stands at EUR 85.0 of 200).
