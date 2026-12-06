# Panel 06 - Story editor and factual integrity (case 448)

Tags: **[S]** sourced, **[OJ]** my own judgement, **[V]** verified in our own files or data in this session, **[NV]** not verified.

## 0. Facts that shape everything

- Read: owner feedback, English final v1546 and plan 19 (live via `case_source`), Test 1 source, Desktop V3 (35 scenes), `drama_writer.md`, `act_task.md`, `audiodrama.json`.
- **Unused primary source:** the published sentencing remarks, *R v Sansom and Watt*, Mrs Justice Cutts, Central Criminal Court, 30 Jan 2025 (judiciary.uk; I read all 46 paragraphs through the sentences) **[S][V]**. It holds scenes the final omits: the 1 March "party" messages, a friend overhearing Sarah's call, the defence submission for Watts, the plea dates, the words "Stand up."
- **There was no trial.** Both pleaded guilty (Sansom 26 Sept 2024, pleas indicated 19 June 2024) **[S]**. Real court events: the preliminary hearing of 11 April 2024 (prosecutor Tom Little KC, final act 4) and the **sentencing hearing**. V3 Scene 14 stages examination of a CCTV "image expert" in court; nothing like it happened in a plea case. It is invented procedure presented as a finding and must go **[V]**.
- Measured speech is about 2.0 words/s (`measure.json`), not the configured 150/min; 30 minutes with ambience and pauses carry roughly 2,600-3,000 words **[V]**. So 3,050 words is the right size; the "summary" feeling comes from **35 scenes in 30 minutes (about 51 s each)** **[OJ]**.
- Checks for the final: Watts's "30 years" is before 275 remand days; the order is **29 years 90 days** (paras 44, 46); the judiciary title says "Watt", the text "Watts" **[S]**.

## 1. Research findings (short)

- BBC, Ofcom s.7/s.8, Channel 4: portrayals of real people need a well-sourced evidence base; say whether the piece is dramatised documentary or "inspired by"; reduce distress to victims' relatives; tell immediate family where feasible **[S, search summaries; bbc.co.uk not opened]**.
- ABA on docudramas: invented dialogue and scenes are allowed; invention that changes meaning about a real person carries liability **[S]**.
- Craft guides (weak): open each scene with sound plus a little dialogue; vary track lengths; Swain: emotional reaction lives in the sequel, which Test 1 skipped **[S]**.
- English courts use no gavel (title of a Conversation article, not read) **[NV]**; the authentic cue is the usher: "All rise", door, silence.

## 2. (a) Cutting the story into scenes

### 2.1 Principles
1. **Play once, confirm once.** Each fact is dramatised in the one place where it can be heard happening; later it gets a clause, not a scene.
2. **A scene is a place, a time layer, 2-4 people, one want, one turn.** If the beat has no person who wants something and meets resistance, it is not a scene.
3. **Minimum 75 s** per played scene (except marked sound-only bridges of 10-25 s). Average target 2 min. Count: **13-14 scenes** in 30 min, not 35.
4. **Tiers** by the plan: **A (play in full, 2-5 min)** = beat that opens or answers a plan `open_loop`/`resolved_loop` and has people who were present; **B (merge)** = beat with no loop effect: join it to the neighbouring scene with the same place or people; **C (narrator, one line, at most 12 s)** = dates, press errors (Standard's "48"), counts, legal terms, anything with no voice.
5. The Facebook photo and the Standard's age error are tier C (or the last 20 s of the pathologist scene).
6. Do not play the killing, the dismemberment or the sexual messages beyond the judge's own quotes **[OJ]**.

### 2.2 Algorithm on plan + English final
1. Per plan beat extract `anchors`: sentence ids of the final (and the `F###` ids in `do_not_reveal`, which I take to be the fact ledger **[NV]**).
2. Tag: loops opened/answered, persons present in the real event, place, time layer (present / past / memory), `playable` (two present people), weight (loop change x2 + irreversibility + emotional peak).
3. Tier by 2.1.4; same place and persons merge in order; a merge never moves a fact across its reveal act.
4. Allot minutes by weight, floor 75 s, fit to the total; 2-4 scenes per act.
5. Output a **scene card** (place, layer, voices, introduction plan, purpose, anchors, length); the writer gets one card at a time: "reach only these anchors".
6. Gate: no place sound, no introduction for a new voice, or an anchor from a later act fails the card.

### 2.3 Budget (30 min)
| Act | Min | Scenes (played) |
|---|---|---|
| 1 Dog and bone | 4.5 | park call, field, family memory |
| 2 The name | 3.5 | identification at the family home, mortuary with the pathologist |
| 3 Second place | 2.5 | river workers and the call to the family |
| 4 Heavy bags | 4.0 | CCTV room, April hearing fragment |
| 5 Two arrests | 4.0 | forensic lab, police statement to the press |
| 6 Two names | 5.0 | probation file and names, the lure |
| 7 The court | 6.5 | sentencing (5.0), coda outside (1.5) |

### 2.4 First five minutes (scene cards)

**Opening (0:00-0:15)** narrator over music: the adaptation label ("Based on a real case; some scenes are imagined."). Next narrator line only at 3:45.

**Scene 1, 0:15-2:15, Rowdown Fields, 2 April 2024, present.** Voices: dog walker, call-handler, (heard in the room) other call-handlers. Purpose: first question. Sound-first: wind, dog, then cut to a control room (phones, keys, a colleague's "Emergency, which service?" far away). Introduction: the call-handler says "Emergency, which service?"; the walker gives place. Anchors: ~9 am, Rowdown Fields, New Addington, a dog uncovered a bone, he thinks it is human, he is told not to touch. Ends on the handler dispatching. Length 120 s.

**Scene 2, 2:15-3:45, the field, same day, present.** Voices: uniformed officer, detective (called "sir"/"detective" by the officer), search officer. Purpose: scale of the find and the first absences. Cordon tape, boots, a rustle of a metal sheet. The officer says "Detective, there is more under the sheet." Anchors: arms, legs, head, some under a metal sheet; no clothes. Not said: how she died. 90 s.

**Bridge, 3:45-3:55, sound-only:** wind fades, a single piano note, narrator: "Twenty-five days earlier she was last seen alive, in Sutton." (Anchor: last seen evening of 8 March). 10 s.

**Scene 3, 3:55-5:00, memory layer, "as her parents remember her".** Voices: the woman (unnamed: "love", "darling"), mother, father; children never speak (off-mic only). Place: parents' kitchen, introduced by cups, a kettle, the mother's "Sit, David, the tea's getting cold." she talks without pause, the father tries "Sarah-" ... no, no name: "Love-", she answers with ten sentences, the mother laughs. Warm timbre (past layer). Anchors: 38, daughter, mother of two (12 and 15), bubbly, chatty, funny. Ends with fade-out on her laugh, then a silence, then the present theme (a lower, colder tone). 65 s. Invented: the kitchen, the everyday words. The scene is labelled by the narrator as a memory in its opening tag ("her parents describe her like this").

Next card (5:00-7:30): the identification at the parents' home (act 2), where the name first appears.

## 3. (b) The full court scene (act 7, about 5 minutes)

**Real shape [S]:** sentencing, not trial. Order of the real hearing as the remarks show it: the judge on the pleas; the Crown's account; counsel for Watts submitted that there was no evidence of sexual conduct (para 36); the judge's remarks; "Stand up."; the sentences.

**Scene card.** Place: Central Criminal Court (Old Bailey), 30 Jan 2025, present. Voices: clerk/usher, judge (Mrs Justice Cutts), prosecutor, counsel for Watts. Sansom and Watts do not speak (nothing in the sources says they did **[NV]**). Gallery: unnamed murmur only.

| Order | Content | Anchors | ~Time |
|---|---|---|---|
| 1 | Corridor, heavy door, crowd murmur; usher: "All rise." Judge enters; usher: "Be seated." Clerk: "The Crown against Steven Sansom and Gemma Watts." | court, case name | 0:30 |
| 2 | Judge to the prosecutor ("Yes, prosecutor"): pleas to murder and perverting justice at the earliest opportunity. The Crown reminds that the plea spared the family a trial. | pleas, no trial | 0:40 |
| 3 | Counsel for Watts rises: no evidence the killing was sexual as well as sadistic. Judge: "I reject that proposition" and why (messages). Only real adversarial moment. | para 36 | 0:50 |
| 4 | Judge's remarks in four movements, each with its own sound and a breath: (i) Sarah (38, children, "greatest misfortune was to know the two of you", she introduced them); (ii) the plan and the lure; (iii) after the killing, the chirpy neighbour, hacksaw, cleaning, fire, never found clothes, Watts's words to the Bronzefield officer, "we are not evil", "love lasts my evil twin"; (iv) the law in one plain sentence: whole-life order for one, a minimum term for the other. | paras 1, 10-23 | 2:00 |
| 5 | "Stand up." Sansom: life, no minimum term. Watts: life, minimum term, then parole board, licence for life. Five years concurrent. Silence 4 s. Door. | paras 45-46 | 0:50 |

Owner pt 7 asks for crowd and gavel: use hush and usher; a gavel is possible as a stylised option, flagged as not English practice. Judge's lines are cut from the real remarks and keep their wording; counsel lines are invented procedure restating only what the remarks show was argued. Do **not** name prosecuting counsel at the sentencing (the final names Little only for 11 April; who prosecuted the sentencing is **[NV]**): Persian "Mr. prosecutor" and "Madam defence counsel" meet owner pt 6 without a made-up name. 

## 4. (c) Integrity rules for invented dialogue

1. **Three classes.** *Sourced* (said or found by court, police, judge, public statement): meaning exact. *Procedure* (usher calls, "please be quiet", summoning, tea, dog sounds): free. *Colour* (everyday words around a sourced fact): allowed, never a new fact.
2. **Never invented:** a confession, accusation, motive, memory or opinion not in the sources; any demeanour of a convicted person in court; any scene showing the victim doing something unsourced that could reflect on her (drugs, money, dates). Frame with the judge: "nothing Sarah did made her deserve this" **[S, para 15]**.
3. **Convicted persons:** their sourced words only, each tied to its source ("He said weeks later..."). The slur "dirty crackhead" is voiced only inside the judge's remarks, followed by her rebuttal.
4. **Family (living):** only publicly quoted statements ("broken", thanks for sparing a trial); no invented grief speeches or views on the culprits; no funeral dialogue (music, two narrator lines). **The children never speak**; their sex is not in the final **[OJ]**.
5. **Roles stay roles**, including the friend who overheard Sarah's call (named in the remarks, a private person).
6. **Label:** opening sentence (program) and a closing sentence: parts are imagined, court findings quoted; same in all languages.
7. **Poirot rule:** victim from act 2, culprits from act 6; the act-4 April hearing fragment says "the two defendants", no roll call; also in cast roles, sound cues, scene titles.
8. **Legal [OJ, not advice]:** defamation risk of the convicted is low after pleas; privacy and distress of living relatives is the real risk. Have label and family scenes read by a media lawyer.

## 5. (d) The narrator

Only for: the label, a time jump the sound cannot carry, dates and numbers, press errors, legal terms, the funeral. At most **one sentence of 15 words** between scenes; never a whole event; none before a scene that opens with a clear voice and place sound; in court only the closing line. Lower `narrator_share_max` from 0.35 to about 0.15 **[OJ]**; character facts ("she is 38") are shown, not told.

## 6. (e) Persons known only by role

Each role has an **introduction plan** in the scene card: at first speech another person addresses them by title ("Detective", "Doctor", "Your Honour", "Madam prosecutor") or they announce themselves ("Emergency, which service?"). One voice per role, never an invented personal name.

## 7. (f) Fact-anchor checker

1. The scene card lists `anchors`: English-final sentence ids (or remark paragraph numbers) with the exact claim.
2. A Sonnet verifier gets the scene (back-translated to English), the anchors and the whole final; per anchor `present / contradicted / absent` with the quoted line; per new factual claim `supported / colour / unsupported`.
3. Fail on any contradicted, unsupported or absent anchor, any name before its reveal act, any demeanour of a convicted person, any speaking child.
4. Before the model, a deterministic check: forbidden names by act and a term table (whole-life, minimum term, 29 years 90 days).

## 8. (g) Critique of Test 1 and 1563 against owner points 1, 4, 6, 7

- **Pt 1:** Test 1 has six scenes in five minutes; Scene 4 (the mother's "I am broken") is a dozen lines and every scene ends on a cue, not a turn.
- **Pt 4/6:** Scene 2: the officer asks the walker "Is this the place?", but nobody addresses the detective by title. Scene 3 opens on cups and "why do you look at me like that?"; the listener learns these are the family only from the narrator at the end. Scene 6: a detective tells the family the DNA result and no one calls him "Detective".
- **Pt 7:** the narrator carries many facts in Test 1 (date, time, 25 days, inquiry, announcement); Scene 5 is a conversation made to explain one fact. V3 Scene 9 (Facebook photo) is a short scene with the single job "the father posted a photo"; V3 has many such scenes.
- **Sequence error:** Scene 4 has the detective asking the parents about their daughter *before* the identification scene, while the final says the parents "later" describe her. Put it inside the identification scene.
- **Name in Scene 6:** by the plan the name belongs to act 2, so the rule is kept. The defect is that act 1 lasts about 3.5 minutes, so "who is she?" is not held long enough and the name has no build-up. Fix by the budget: name at about 5:30.

## 9. Open questions for the other experts

1. **Length:** court in full (5 min) with 13 scenes in 30 min, or 40-45 min? Can sound make the court recognisable in 6 s without a gavel?
2. Music: which cue marks the memory layer so scene 3 needs no narrator?
3. Casting: nine voices for about 14 scenes; parents, judge and detective must not blur.
4. Performance: how does the father's grief stay constant after identification while the judge stays formal?
5. Pipeline: can the judiciary remarks join the fact ledger as a verified second source?

## 10. Risks

- Without the remarks the writer invents the lure and plea scenes.
- Counsel's court lines are invented procedure and may be read as quotes; the closing label must say so.
- The "no invented grief" rule makes act 2 less intimate; the owner must accept it.
- Not verified: sentencing counsel names, who attended, the family's view of a drama, current BBC/Ofcom wording.

## Sources
- Sentencing remarks R v Sansom and Watt: https://www.judiciary.uk/wp-content/uploads/2025/01/R-v-Sansom-and-Watt.pdf
- Ofcom guidance s.7: https://www.ofcom.org.uk/siteassets/resources/documents/tv-radio-and-on-demand/broadcast-guidance/programme-guidance/broadcast-code-guidance/section7.pdf
- Channel 4 fairness: https://channel4.com/4compliance/regulatory-considerations/fairness
- ABA docudramas: https://www.americanbar.org/groups/communications_law/publications/communications_lawyer/2023-summer/in-pickle-vetting-and-litigating-docudramas/
- Swain scene and sequel: https://en.wikipedia.org/wiki/Scene_and_sequel
- BBC Editorial Guidelines (not opened); craft guides (Tanner, Descript, NPR) and The Conversation "No gavels" (titles only)
