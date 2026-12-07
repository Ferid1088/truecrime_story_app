# Test 2 report: the first scenes of case 448 (fa), made by the app's own path (2026-12-07)

File: `~/Desktop/Fall 448 - Hoerspiel 5 Minuten (Test 2).mp3` (+ `.txt`, the performed screenplay). Length 417 s = 6.9 min: the Director's first three cards whole (the nearest whole scenes to five minutes were two cards = 3.8 min or three = 6.9 min; three were taken). It is a test: nothing here is approved for the owner.

## How it was made (all app code, no hand-written text, no manual patching)
1. `scripts/audiodrama_plan.py` : `case_source` (plan 19, English final v1546) -> `Director` (cast plan, 13 cards, plan review with reviewer questions and anchor verifier; 13 resumed runs, EUR 10.87).
2. `scripts/audiodrama_cards_run.py --stage dialogue --cards 3` : `DialogueWriter` per card (gpt-6.1-sol, checked against the card), native review (claude-sonnet-5-5) with corrections taken back where they break a check, `DialogueReviewer` questions.
3. `scripts/audiodrama_calibrate.py` : the four state tags per cast voice (no tag word leaked).
4. `--stage perform` : `StatefulPerformer` (state chain), interaction plan, scratch drama version 1569 (not 1561-1563).
5. `--stage voice` : dry takes (3,790 characters), `--stage mix` : voice matching (P1), library beds, spots, motifs, background voices, transitions, mix, QA, report.

## Plan of the three scenes
| scene | card | location | layer | transition | start | voices run | first voice after | spots | background lines | music |
|---|---|---|---|---|---|---|---|---|---|---|
| S1 | act1-1 | outdoor_open | present | opening | 0.0 s | 100.8 s | 8.0 s | 3 | 2 | theme_open, grief |
| S2 | act1-2 | police_office | present | same_time_new_place | 115.1 s | 103.8 s | 3.0 s | 3 | 2 | grief |
| S3 | act2-1 | police_office | present | opening | 224.9 s | 171.2 s | 3.5 s | 3 | 2 | grief, theme_close |

## Measurements (measure.json)
| metric | value | threshold | verdict | note |
|---|---|---|---|---|
| master loudness (LUFS) | -20.9 | -21..-19 | pass |  |
| master true peak (dBTP, file) | -2.1 | <= -1.5 | pass |  |
| ambience beds under voices, ducked (LU) | -18.5 | -21..-12 (bed -15..-18 plus the 3 dB duck) | pass |  |
| ambience beds under voices, unducked (LU) | -15.7 | -18..-12 | pass |  |
| music underscores under voices, ducked (LU) | -14.4 | -17..-10 (underscore -10..-14 plus the duck) | pass |  |
| digital-zero gaps over 0.2 s | 0 | 0 | pass |  |
| limited share of samples | 0.0 | <= 0.001 | pass |  |
| narrator share of the words | 0.013 | <= 0.15 | pass |  |
| hard dialogue-check findings in the finished text | 0 | 0 | pass |  |
| close-family lines after the death carrying grief | 1.0 | >= 0.9 | pass |  |
| largest tears step between two lines of a person | 0.22 | <= 0.5 | pass |  |
| state records | 37 |  | info | per role: مأمور تحقیق 19, مردِ سگ‌گردان 5, پدر 13 |

Declared: the first measurement of this mix (before the review) judged the ducked ambience beds (-18.5 LU) and the ducked music (-14.4 LU) against -18..-12 and -14..-10 and marked both FAIL; the design's own numbers (bed -15..-18 and music -10..-14 under the voice, plus the 3 dB duck) make -21..-12 and -17..-10 the right ranges for the ducked layers. The ranges now live in config `report` and the verdicts above use them; the audio is the same.

QA findings left open (all warnings, `action none`): 4
- few_interruptions : 0 planned interruptions in 38 lines (0.0 per 100); at least 5 per 100
- filler_rate : مأمور تحقیق: 0.0 fillers per 100 words, the traits ask for 3.2 (within x0.5 .. x2)
- filler_rate : پدر: 0.0 fillers per 100 words, the traits ask for 7.6 (within x0.5 .. x2)
- music_count : 5 music cues in 6.9 min: 3.6 per 5 minutes, the config asks for 4-7

## Tag calibration per voice (data/audiodrama/calibration.json)
| voice | tag | pitch vs plain (semitones) | loudness LUFS | leaked words |
|---|---|---|---|---|
| Aran (مأمور تحقیق) | plain | 0.0 | -22.5 | - |
| Aran (مأمور تحقیق) | grief_quiet | -4.47 | -26.3 | - |
| Aran (مأمور تحقیق) | grief_trembling | -2.24 | -26.1 | - |
| Aran (مأمور تحقیق) | crying | 4.02 | -23.2 | - |
| Aran (مأمور تحقیق) | angry | 7.37 | -20.1 | - |
| Mard (پدر) | plain | 0.0 | -21.1 | - |
| Mard (پدر) | grief_quiet | -6.69 | -25.7 | - |
| Mard (پدر) | grief_trembling | -2.45 | -24.5 | - |
| Mard (پدر) | crying | 3.07 | -23.4 | - |
| Mard (پدر) | angry | 5.96 | -19.4 | - |
| Mohsen (مردِ سگ‌گردان) | plain | 0.0 | -17.9 | - |
| Mohsen (مردِ سگ‌گردان) | grief_quiet | -6.65 | -23.3 | - |
| Mohsen (مردِ سگ‌گردان) | grief_trembling | -3.63 | -22.6 | - |
| Mohsen (مردِ سگ‌گردان) | crying | 3.92 | -19.4 | - |
| Mohsen (مردِ سگ‌گردان) | angry | 4.76 | -17.6 | - |
| Amitis (مراجعه‌کننده) | plain | 0.0 | -18.5 | - |
| Amitis (مراجعه‌کننده) | grief_quiet | -1.69 | -26.7 | - |
| Amitis (مراجعه‌کننده) | grief_trembling | 0.3 | -22.0 | - |
| Amitis (مراجعه‌کننده) | crying | 2.16 | -19.9 | - |
| Amitis (مراجعه‌کننده) | angry | 2.35 | -18.0 | - |
The tags move the pitch in the intended direction (quiet grief lower, crying and anger higher) and no voice speaks a tag word (recogniser transcript). One sentence, one seed per voice: a small sample.

## What to listen for (minute : question)
1. 0:08 and 1:58 and 3:48, the first 15 s of each scene: do you know where you are (field, police office) and who is speaking?
2. 0:08-0:30: is the detective introduced by his own words as you wanted (the plan gives him a self-introduction; the dog walker is introduced by himself too)?
3. 0:08-1:50: the card asks the dog walker to answer in short phrases and pauses (a terse trait, not measured by a check): does he sound like that, and does the detective not talk him down?
4. 1:58-3:40: does the father's sadness persist from his first word to the end, with no cheerful voice?
5. 1:58-3:40: the father's tears rise 0.3, 0.5, 0.72 in his first three lines and again to 0.69 later: is that a gradual rise into crying, not a flip, and is it grief, not strain?
6. 1:55 and 3:45: the change between scenes: fade, a small room-tone silence, the next bed before the first voice. (No past/present time jump occurs in these three scenes: the jump recipes are tested by numbers only.)
7. whole piece: is the music enough (5 cues in 6.9 min against 4-7 per 5 min asked) and is it your style?
8. whole piece: do the voices sit in one place (compare with Test 1)?
9. 0:08-0:12, 1:58-2:05, 3:48-3:55: do the background lines (bystander) sound like Persian people?
10. whole piece: is the Persian register right (the father's old forms, the detective's formal job words)?
11. any line that sounds translated.
12. is anything said twice that you already heard (the plan's redundancy rules say no).

## Review of this build (independent agent, report only)
Recommendation: repair list, then accept. Repaired after it: report thresholds to config and declared (above); a tempo jump over 0.2 between two lines of a person is now hard; sentence lookups fail only on a missing sentence; dialogue check numbers in config. Left as designed or open: the plan's adjacent-same-place merge fires only for the same act, time layer and people (a wider rule made the Director fail repeatedly; scenes S2 and S3 of this test are both the police office with different people); the court scene, a time jump and crying beyond 0.72 tears have no live evidence (unit tests only); versions 1561-1563 were not touched (no code path writes them) but their old approvals have no matching hash and need a new voice review before a re-render.

## Not proven (cannot be judged without a listener)
- whether a scene feels prepared
- whether grief sounds like grief and not like strain
- whether a sob is a sob
- whether the Persian is natural and the register fits the age
- whether the background voices sound like Persian people
- whether the court is recognised
- whether the past sounds relaxed
- whether the music and the time changes are 'our style'
- whether the voices share a room by ear (the metrics show equal levels, floors and tone, not a room)
- whether any invented family line is acceptable
- Whether the Director's plan is good drama: it is conservative (no mother or victim voice, family grief carried by the father, many scenes in the police office) because every speaking role has its own voice and only two women's voices exist (judge and one background voice).
- Not run in this test: a time jump (to_past/to_present), the court scene, crying (the father's tears stay under 0.7 in the first scenes, the chain allows it).

## Costs
See the final report; ledger delta of case 448 for P2-P5 is EUR 12.76.
