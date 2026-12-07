# Test 4 report: the first scenes of case 448 (fa) after text quality v3 (2026-12-07)

Files: `~/Desktop/Fall 448 - Hoerspiel 5 Minuten (Test 4).mp3` (292 s = 4.9 min) and `.txt` (the performed screenplay). Mixed with the background staging of Test 3 (commit 7d9f331). A test, nothing here is approved for the owner.

## Plain verdict
Better than Test 2 in the points the supervisor and the owner named, but NOT good yet. Scene 1 (a call to the police, the officers arrive, the search) is now played in real time and reads as a scene. Scene 2 (the parents) still reads forced: the plan gave the two people introduction tokens of the form "you are the mother / you are the father" and the writer could not find a natural line for them; the scene is two people setting down cups, the grief is shown, but there is little story in it. The reviewer model still marks 5 hard findings in the finished text (listed below). Read it before you listen.

## How it was made
Plan: `scripts/audiodrama_plan.py --acts 1` (Director, cast plan + act 1 cards, a cheap test of the first minutes: only the first act of the story was planned, the Director saw only that act). The plan review (language model) did not pass: its remaining hard findings are "prepared / invented / anchor absent" about act 1-2 (it wants the family scene to carry the source's wording, which is the opposite of the new rule). The deterministic plan checks pass (merge, action, cast, bridges); a repeating bridge card was dropped by the program's rule. I took the Director's last cards as they were; this is declared, not a pass of the plan review. Dialogue (`--stage dialogue`: writer with no source sentences, craft checks, reviewer repair rounds, native review), calibration of the cast voices (new voices Hengameh, Hamid, Arash, Mohammad were calibrated), performance with the state chain, dry takes, mix.

## Before and after (Test 2 text against Test 4 text; measured on the performed screenplays)
| item | Test 2 | Test 4 |
|---|---|---|
| 1 report register: lines citing a source/statement | 2 | 0 |
| 1 longest turn (words) | 70 | 21 |
| 2 question share of the lines | 38 % | 3 % |
| 2 the event itself played (discovery, call, arrival, search found) | recounted to an officer | played: call, arrival, find (scene 1) |
| 3 two scenes of one place and people | not merged (Director failed) | rule holds across acts; program merge works across acts (unit test); live: the plan had no such pair |
| 4 lines with sir/madam/title address | 21 of 37 | 3 of 38 |
| 4 phrase of 4 words in 3 or more lines | 0 | 0 |
| 5 deliveries of the father (distinct, longest run) | 2, 5 | 3, 3 |
| 5 deliveries of the mother (distinct, longest run) | not in Test 2 | 3, 3 (crying only in the middle) |
| 6 cut-off lines (dash) | 0 | 3 |
| 6 fillers per 100 words (all characters) | 0.5 | 0.5 (not better: fillers are not enforced for officers and grieving people, see open points) |
| 7 month names in a character's mouth | 3 | 0 |
| 7 lines with more than 2 number words | 3 | 0 |
| 7 self-introduction like a form | 2 ("I am the owner of this dog") | 1: "you are the father" between the parents (see verdict) |
| 8 speaking roles in the scenes | 4 | 5 (dog owner, officer, search officer, mother, father) plus 2 background voices |
| 8 a cast role with no line | 1 | 0 |
| 9 reviewer hard findings repaired before dry takes | 0 of 11 | the repair rounds ran (2 rounds); 5 hard findings of the last review remain |

Interruptions: the QA no longer reports few_interruptions (3 dash lines carried planned interruptions).

## Measurements of the mix (measure.json)
| metric | value | threshold | verdict |
|---|---|---|---|
| master loudness (LUFS) | -21.4 | -21..-19 | FAIL by 0.4 (the calm bed of Test 3; not touched) |
| master true peak (dBTP) | -1.7 | <= -1.5 | pass |
| ambience bed under voices, ducked / unducked (LU) | -24.2 / -21.5 | -27..-23 / -26..-20 | pass |
| music under speech | -21.9 LU, 4 % of the speech | <= -20, <= 10 % | pass |
| spots per scene (most) / repeats / with a reason | 2 / 0 / 3 of 3 | <= 3 / 0 / all | pass |
| narrator share of the words | 5.1 % | <= 15 % | pass |
| hard dialogue-check findings in the finished text | 0 | 0 | pass |
| largest tears step between two lines | 0.18 | <= 0.5 | pass |
| library sounds heard | 5 of 6 accepted (a cup sound rejected: not the intended sound) | | info |

QA findings left open (warnings): narrator sentences average 14 words (limit 12); an unsure person without a filler (L010); fillers per 100 words of the dog owner 2.1 (traits ask 6.4), officer 0.0, mother 0.0, father 0.0 (the grieving people break sentences instead; the officer's class is under the floor of the check). Open warnings of the dialogue check: three anchors' keywords not spoken (now a warning by design).

## Reviewer model on the finished text (5 hard)
Scene 1: the first line gives place and event "like a report" (park name and the find in one tidy sentence); the officer's closing "the body is not complete, parts are missing" sounds like a summary of the source; the call to the police is not heard in full. Scene 2: "you are the father / you are the mother" announced like a form; the daughter is first named late; the introduction of the two people is not clear. Bridge: the narrator reads the last sighting (date, place, 25 days) like a note.

## Listener model on the dry takes (all 40 lines, all scenes incl. the grief scene; `scripts/audiodrama_listen.py`, `voice_listener.json`)
35 of 40 lines pass (words same, feeling matches, natural, no glitch). 5 flagged: L002 (dog owner, first line: sounds calm, not breathless), L006 (whispered calm instead of restless), L013 (flat, segmented, "robotic pacing"), L015 (search officer: no worry, a noise between phrases at 2 s), L034 (father: voice jumps from a soft breath to a loud normal voice halfway through). The grief scene: 15 of 16 lines pass, the one flagged is the father's L034. A model's ear is not the owner's ear.

## What to listen for (minute : question)
1. 0:05-0:40: is the call to the police believable (panic, dog, short phrases)? does the officer sound like a person on the phone and not like a briefing?
2. 0:40-1:40: do the arriving officers sound like people working (orders, a find, a half-sentence), or like a report?
3. 0:40-2:30: is "sir"/"officer" still a tic? (3 lines in 38.)
4. 2:30-4:15: the parents' scene: is the grief an arc (quiet, trembling, one crying in the middle) and not one note? does "you are the mother / you are the father" jump out?
5. 2:30-4:15: do the cups and the sitting give the scene a drive, or is it empty?
6. 4:15: the closing narrator sentence (date, place, 25 days): too much like a note?
7. whole piece: the voice of L002, L006, L013, L015, L034 (flagged by the listener model).
8. whole piece: interruptions: do the cut-offs (3) sound like people overrunning each other?
9. whole piece: does anything sound translated?

## Not proven
Whether any scene "plays like a play with subtext" (only your ear can say; I judge scene 1 acceptable, scene 2 not); whether Persian is natural; whether the non-Persian word lists of the new checks are right (written without a native check, only Persian was run live); whether the plan review would pass with the new Director prompts on all acts (only act 1 was planned; act 2 of the source is all news and press facts and the Director made only narrator bridges of it: that was caught by the narrator-share check; the new prompt asks for a played scene there, not verified); the second live case: no cheap other case existed, so the unit tests use invented cases (a lighthouse keeper, a ferryman, a constable) and the live run is case 448 through generic inputs only.

## Costs
Booked in the ledger of case 448 since the start of this task (my calls; the sound listener and spot placer calls of the other agent excluded): about EUR 7.5 of language model calls (Director plan and repairs 2.2, plan review and anchor verifier 1.0, dialogue writer 1.5, dialogue reviewer 1.2, performance 1.1, spoken reviewer 0.3, voice listener 0.1, interaction 0.1, others). Not booked in the ledger, calculated: Eleven v4 voice about 5,000 characters (calibration 1,192; the first dry-take run that stopped at an empty piece; the second 2,611) at EUR 71.5 per million = about EUR 0.36; library sounds of this mix mostly cached, assumed under EUR 0.3 (EUR 0.27 per minute assumed, not verified). Total about EUR 8.2 of the EUR 20 (raised to 30 by the coordinator).
