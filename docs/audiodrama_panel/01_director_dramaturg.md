# Panel 1 of 6: director and dramaturg (2026-12-06)

Labels: [S#] = sourced (list at the end). [J] = my own judgement; every number marked [J] is a starting value to tune by ear. The sources are mostly teaching pages and practitioner blogs, no BBC manual: I could not open the BBC Writers Room page or the Goldmiths chapter, and two pages came only as search summaries (marked). Sources give almost no seconds or word counts for scenes; those below are mine.

## 0. Diagnosis
The writer prompt asks for scenes "played, not retold", but has no rule for how a scene is entered, how long it lives, or who the listener meets first. The result is a film-style cut: 35 scenes in V3, many of 3 to 10 turns, each opened by one foley line and closed by a pause. On film the eye sees the place; in audio the same cut gives "three disembodied voices" [S1]. Too many scene changes is the classic screenwriter's error in audio, and sound must signal each change [S4]. The fix is mostly planning (fewer, longer, anchored scenes), not mixing.

## A. Scene design

### A1. Principles
1. One scene = one place, one time layer, one dramatic question, one emotional movement. No question and no movement = a beat, not a scene [J].
2. Place is told by sound first, then confirmed by a line of dialogue ("signposting": sound plus a line telling where we are, much faster than a film establishing shot) [S1, S3].
3. The narrator is a hinge. A narrator who lives inside the scene pulls the listener out [S3]; most audio drama has none and explains from inside the scene [S5]. Our narrator may give a date or a jump, never the place, never who is who, never a feeling [J].

### A2. Length by function [J]
Check against measured pace in measure.json (about 2 to 3 words/s is my assumption).
| Function | Seconds | Words | Turns |
|---|---|---|---|
| Hook (find, call) | 60-100 | 150-250 | 10-20 |
| Establishing a workplace/home | 70-120 | 180-300 | 12-25 |
| Questioning, confrontation, argument | 90-180 | 250-450 | 20-40 |
| Evidence / reveal | 60-120 | 150-300 | 10-25 |
| Court hearing | 150-300 | 400-800 | 25-60 in 3 movements |
| Bridge (call, text read aloud) | 15-40 | 40-100 | 3-8, only with a turning point |

Checker limits [J]: a non-bridge scene has at least 12 turns and 150 words; bridges at most 10 % of runtime; non-court scene at most 450 words (split at a change of place); at most 4 speaking voices per scene (a writer guide says "not more than about four"; I found no source for three) [S6].

### A3. Merge or drop (checker-applicable) [J]
Merge into a neighbour, or reduce to one narrator sentence, when: under 10 turns and no new fact that changes someone's state; the scene is a fact about the world (a post, a news item, a date) and not a human exchange; two adjacent scenes have the same people in the same emotional state. Example: V3 Scene 9 "عکس دونفره" (father posts a photo: narrator line plus 6 short turns, 2 pauses) goes into the parents' family scene ("what do we know"), the photo being an object in the talk; the narrator needs one sentence. Same test for Scenes 8, 12, 25, 31, 32.

### A4. What gets a full scene
Any event the listener must understand "in the room": the discovery, the call and first attendance, the family informed, the key interview, each turning point where someone changes the plan, the arrests, the trial. The court is where the authorities speak the payoff; a summary loses what the drama promised.
Court in 3 movements [J, from the owner's description and ordinary procedure]:
1. Entry: crowd walla, doors, usher "all rise", gavel, judge: "The court is in session, please be quiet", names the matter.
2. Argument: judge summons by title: "I invite the prosecutor, Mr. X, to speak." "I ask the defence counsel, Mrs. Y, to come and, if she has a defence, to give it." A witness or expert is questioned; gallery murmur after the hardest sentence.
3. Judgement: reasons, sentence, silence, a sob, gavel, exit noise.
The reasons may be shortened, but each decisive reason in the final story is spoken by someone in the room; the narrator adds nothing the room can say.

### A5. Entering a scene (arrival kit) [J]
Within the first 15 s: (1) an ambience bed, not one spot effect: office = phones, printer, keyboards, kettle; home = clock, tap, TV in another room; court = hall hum [S1, S5]; (2) walla: 2 to 4 background lines between secondary voices, mixed @far, that name the place by use ("Mr. Investigator is in", "the duty desk"); (3) a spoken anchor within the first 3 turns: place or title named by someone with a reason to say it; (4) the first speaker differs from the last speaker of the previous scene [S2]; (5) the first line is already in motion, not exposition. Never: one effect, then plot dialogue (today's pattern).

### A6. Ending a scene [J]
Button (closing line, 0.6 to 1.0 s of room, next bed); fade-under (voices and bed fade, next bed rises; used for time jumps); hand-off (a question answered by the first word of the next scene elsewhere; at most twice per act); cliff (an interrupting sound; act ends only). Replace the fixed `scene_gap_min_s 1.2 / max 2.5` by gap per ending type (my starting values: button 0.8, fade-under 2.0 with overlap, hand-off 0, act end 3.0).

### A7. Scene card (produced and reviewed BEFORE dialogue)
Fields: `id`, `act`, `function`, `location`, `ambience` (3 sounds, one recurring per location), `listening_point` (where the listener stands), `time_layer`, `date_said_aloud`, `characters` (max 4), per character: `first_appearance`, `introduction_method` (B1), `entry_state`, `exit_state` (emotion plus intensity 0 to 3), `grief_baseline` (0 to 3 after the death), `register`, `want`, `obstacle`, `turning_point`, `ending_type`, `entry_walla`, `words_target`, `source_fact_ids`, `withhold`, `trait_demo`. The writer gets one card at a time plus the previous card's exit states.

### A8. Reviewer checks on the plan (mostly code)
1. Length and bridge limits (A2). 2. Adjacent same-location scenes merged. 3. Ambience and walla present or a stated reason. 4. At most 4 voices; every first appearance has a method. 5. Exit state of scene n and entry of n+1 differ by at most one step per person unless a time gap is declared. 6. Grief baseline of relatives never falls after the death. 7. Every time-layer change has a transition type and motif id. 8. `withhold` matches the act rules; scan dialogue, walla, role names, sound descriptions. 9. Court cards have 3 movements. 10. Each `source_fact_id` is spoken by a character, not only by the narrator.

## B. Introducing characters
### B1. Methods
M1 title said by another ("جناب بازپرس"): best for officials and withheld names. M2 self-introduction ("I am ..., I'm in charge of the case"): investigators and experts to strangers. M3 group introduction ("this is the detective for the case"). M4 name said by the other speaker within 3 turns, repeated 2 to 3 times per scene; names help listeners link voice and name, especially for similar voices [S5, S6]. M5 role by function ("Police, where are you?", usher "all rise").
Rule [J]: first appearance gets a name or title within the voice's first 3 turns, said by someone else unless M2.

### B2. Court address [J, for the Persian expert to confirm]
Judge to counsel: title, name only where allowed; counsel and witness to judge: "Your Honour"; judge to gallery: "Please be quiet"; formal full sentences for everybody in the room.

### B3. Poirot rule (victim from act 2, culprits from act 6)
Before the act: roles and titles only, in dialogue, walla, cast role names and sound descriptions. The family says "my girl", "daughter", "she". After the act the name is first spoken by someone with a reason (police announce it, the judge names the accused). A person may be introduced by title first and by name later.

### B4. Cast plan, made once before the cards
Per role: `first_scene`, `method`, `introducing_line`, `voice_type` (age, register), `verbal_tic`, `address_forms` (how he addresses whom), `name_status` (withheld until act n).

## C. Time
### C1. What sources offer [S2]
Voice, music or sound effects mark shifts, and clarity comes first. Tools: fade the narrating voice down while the remembered scene fades up with a different ambience; give recollection voices reverb that dries out toward the present, more reverb on the last words; cross-fade so the past crowds out the present; a rising musical figure into the past and a falling one back; period-contrasted instruments or sound; a spoken date or interval; The Archers uses a short silence plus ambience and relies on dialogue and tone. Do not let the same character close one scene and open the next.

### C2. Rules for the app [J, built on the owner's point 5]
1. One theme, three colours: present (cool, sparse), recent past (warm, light reverb), distant past (music box or piano). A 3 to 6 s sting per layer, one bed per layer ducked after about 10 s.
2. Into the past: the present scene ends with its voice fading (about 1.5 s), about 1 s of silence, the past sting, then the past scene fades IN mid-conversation (first audible line is a reply). The narrator gives at most 4 to 8 words of date, and only for a jump over a week.
3. Back to the present: the past scene ENDS mid-conversation, fades with a small silence (about 1 s), the present sting, then room tone and a new first speaker.
4. Past voices more relaxed: about 3 to 5 % faster, lighter pauses, no grief baseline, higher ease baseline, drier. Present voices after the death carry the grief baseline (D4). Feed this through the card's `time_layer` into the performance pass.
5. A flashback with the victim alive: her relationship or title is audible in the first 3 turns, and a recurring object or sound (kettle, dog) links back to the present.
6. At most one time-layer jump per 90 s.

## D. Behaviour and emotion arcs
### D1. Show, do not tell
Traits come through dialogue and how others react, not narration [S4]; each voice differs in sentence length, vocabulary and tic [S6, S7 (summary only)]. Rules [J]: every trait in the plan gets a behaviour situation (`trait_demo`): X asks one short thing, Y answers at length, X tries three times, Y overrides. Code check: in a trait-demo scene the target has over 60 % of the words and at least 3 interruptions of others (turns ending in "—"). The narrator does not state a trait that was not shown earlier.

### D2. Continuity [J]
Intensity 0 to 3 per turn. No jump over one step between consecutive turns of one speaker unless the card names a trigger (a line from the other person); recovery takes at least 2 turns. Crying is a ramp: voice drops, pause, stumbling, then a sob, then a held silence and a quieter (not neutral) line. At most one emotional peak per 40 s, placed at the turning point. The performance pass should work from `entry_state`, `peak`, `exit_state` per scene, not a tag per sentence.

### D3. Register [J]
Card field `register` (court/police formal; family; friends) plus per person age words. Court: full sentences, titles, no contractions; friends: broken lines. Attraction or liking: softer address, shorter lines, a laugh; as performance field `tone_toward: <role>`.

### D4. Grief persists [J]
After the death every relative has `grief_baseline` 1 to 3, never 0, in all later present scenes; anger, blame or seriousness stack on top. The checker rejects joyful/laughing/chuckle tags for them unless inside a past layer. Heaviest allowed light state: "gentle".

## E. Pipeline (owner point 10) [J]
(1) cast plan, (2) scene list and cards, (3) reviewer on the plan (A8), (4) dialogue per card, (5) performance pass, (6) reviewer on the text. One "director agent" owns 1 to 3 and signs the card list; the writer treats the cards as binding. Fixing a plan is cheaper than fixing a script.

## F. Critique of Test 1 / drama 1563 (V3 text) against the 11 points
1. Scenes too fast: Test 1 has six scenes in 5 min. Scene 3 opens "cup on saucer, chair moved" and talks at once; Scene 4 opens "tissue rustle, room silence" and the detective asks "would you tell us a bit about her?" with no place named. Fix A2, A5.
2. Emotions: Scene 3 goes «شوخ» (joking), «خندان» (laughing), «شوخ», «خندان», «گرم» in 7 turns; Scene 4 goes «گرفته» to «بغض» in 4 turns, then "I'm broken". A tag per line, no arc. Fix D2.
3. Behaviour: Scene 3 tries it. The woman says "go on, I'm not stopping you" and then "why is nobody saying anything?", and the narrator adds "She is thirty-eight". That shows teasing, not talkativeness; the others have as many words as she does, and the narrator tells instead of the scene. Needed: ten sentences to one.
4. Introductions: Scene 3 has mother, father and woman with no names or relation said aloud; Scene 4 has two parents and a detective with no place or title said by anyone. Fix B1, A5.
5. Time: Scene 3 ("before that morning") is a flashback with no motif, no mid-conversation fade-in; a narrator line comes only at the end. Fix C2.
6. Names: characters hardly address each other. Scene 33 judge: "Mrs. Watts, you too were an equal partner in the plan" with no summons beforehand.
7. Summary: Scene 33 (court) is the judge's reasons and sentence as a block (about 25 lines) with narrator inserts quoting messages (lines 9 and 10); no crowd walla beyond one "short murmur", no hearing. Scene 9 should be merged (A3).
8. Register: the judge is formal (good); family and officers are all colloquial without age difference; Scene 34's detective to the mother is one register throughout.
9. Grief: Scene 9, the father says «آرام» (calm) at the photo and the voice came out cheerful. Two repairs: baseline field and a heavier tag at slower pace; also the tag vocabulary has no "heavy" calm.
10. Agent: section E.
11. Backgrounds per voice (not a writing issue, I give only the craft view): a BBC drama studio offers a few basic acoustics modified by electronic reverb, so all voices of a scene share a room [S8, summary only]; advice is to keep voices dry and clean and place them in one acoustic afterwards, with only a small short room reverb [S9, summary only]; a shared room-tone bed under all voices also glues them. Not tested.

Rewrite hint: Scene 3 opens in the kitchen (tap, kettle, TV in another room), the mother says "your tea is going cold", the daughter talks ten sentences to the father's one, no names yet; Scene 4 opens in a station corridor with a clerk saying "Mr. Investigator will see you now"; Scene 33 becomes a full 150 to 300 s hearing.

## Open questions for the other experts
1. Sound engineer: how many ambience layers per location, one shared room per scene, and a motif set per time layer: possible and at what cost?
2. Persian linguist: confirm B2 and age registers; natural Persian for "Mr. Investigator", "I summon".
3. Performance/ElevenLabs: can a grief baseline be held across lines with existing tags, given that «آرام» rendered cheerful?
4. Producer: total runtime wanted? My lengths imply fewer scenes (about 20 to 24 instead of 35) or a longer total.
5. Legal/true-crime: how much hearing dialogue can be dramatised without inventing facts?

## Risks
- Longer scenes need more invention while the writer prompt forbids invented facts: walla and fillers are safe; court and interview lines need strict `source_fact_ids`.
- Too many rules in one writer prompt hurt quality: put structure into cards and checks, keep the writer prompt about voice and behaviour.
- All numbers in A2, C2, D are mine and unvalidated; only the owner can listen.
- Withholding names can sound artificial in Persian; the writer must use relation words.
- Court length raises voice cost; I did not estimate it.

## Sources (read 2026-12-06; the fetch tool summarises, wording not verbatim)
- [S1] https://descript.com/blog/article/scene-blocking-and-staging-how-fiction-podcasts-keep-your-ear-on-the-action
- [S2] https://ruyasonic.com/wrt_time_transitions.htm
- [S3] Search summaries only: https://hearthis.edu.hku.hk/?p=99 and https://www.open.edu/openlearn/course/view.php?id=13725
- [S4] https://www.uncannymagazine.com/article/the-ear-the-eye-and-the-arm-audio-writing/
- [S5] https://discoverpods.com/?p=7654
- [S6] Search summary only: https://stage32.com/blog/Four-Crucial-Guidelines-for-Writing-Compelling-Audio-Drama
- [S7] Search summary only (page 404 on fetch): https://sfwa.org/2022/09/29/tips-tricks-writing-audio-drama/
- [S8] Search summary only: https://www.ioa.org.uk/system/files/publications/AR%20WOOLF%20THE%20DESIGN%20OF%20A%20RADIO%20DRAMA%20STUDIO.pdf
- [S9] Search summary only: https://medium.com/@WoodenOvercoats/making-story-driven-podcasts-on-a-budget-67f2d7a7d645
