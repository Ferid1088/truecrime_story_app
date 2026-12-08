# Audience Engagement Engine (the subscribe call-to-action)

Owner order 2026-12-08. Channel facts: 83.8 % of watch time is on TVs, the audience is mostly over 55. So: calm, large, readable, no hype. The call-to-action
(CTA) is a short, personal word from the narrator to the viewer, never an ad block, and it never disturbs the story.

Code: `app/engagement/` (settings, planner, timeline, voice, overlay, preview). Config: `config/parameters/engagement.json` (every number and every wording).
Tests: `tests/test_engagement.py`. Samples for the owner: `scripts/engagement_demo.py`.

## What a film gets (config `length_tiers`, `slots`)

| Slot | What | Window (share of film length) | Length |
|---|---|---|---|
| film start | nothing | | |
| `visual_early` | discreet animation, no voice | 7.5-12.5 % (about min 5-8 of 65) | 5 s |
| `spoken_mid` | spoken CTA with animation | 23-38 % (min 15-25) | 9 s |
| `visual_late` | discreet animation, no voice | 62-77 % (min 40-50) | 5 s |
| `closing` | spoken CTA with animation, recommends the next film | the end | 15 s |

Films under 12 min get only the closing CTA; 12-35 min the spoken one and the closing; longer films all four. Windows are shares of the film's length, so other
lengths scale. The spoken CTA is chosen first (it is the strictest), then the two reminders.

## How the planner chooses (`planner.py`)

Input: the story's own map, made when the story was analysed. The editorial blueprint's beats carry, per beat, purpose, emotional load, mystery intensity,
the questions it opens and answers, and the pause after it (all judged by the blueprint model); the audio plan carries the cue after each beat (chapter break,
silence, sting, emotional moment). No new model call and no new agent: the judgement of the story is read, not repeated. Beat times come from the rendered
narration timeline when it exists, else from the words.

A CTA sits only on the line between two beats. For every line inside a slot's window:

1. Hard refusals (config `rules`): the beat before is a hook, reveal, time-jump (`timeline`) or chapter-end beat; the beat after is a reveal (build-up) or a
   time jump; the story holds a dramatic or silent pause there; a cliffhanger (the beat before is at high mystery and leaves a question open); for a spoken CTA
   an emotional scene (high emotional load before); for a picture-only reminder a tension peak (high emotion and high mystery).
2. Score of the lines left: a natural transition (transition beat, chapter-break cue, act boundary), calm before (low emotion, low mystery), a question just
   answered, a short pause, nearness to the centre of the window.
3. The best line wins. Lines too close to another CTA (`min_gap_seconds`) or to the end are skipped.
4. No allowed line: the window widens (`widen_steps` x `widen_fraction_step`); still none: the slot is left out and the plan says so. A CTA is never forced.

`EngagementPlanner.check` tests every placed moment against the same rules again (for a plan on a story that changed since).

## Audio (`voice.py`, `timeline.py`)

The narrator is the language's voice from `audio.json` (Bill for all languages), with the narration's style `v3_neutral` and its loudness (two-pass, -16 LUFS, -1.5 dBTP). A wording is paid once
per language: the take on disk (`data/engagement/<lang>/<wording>__<hash>.wav|mp3|json`) is named by a hash of text, voice, model, settings, seed and loudness; a
changed text is a new take, an unchanged one is never paid again. The cost is the channel's, not a case's (not booked in a case ledger). Wordings are listed per language
and the planner varies them (spoken: A, B, C; closing: X, Y). Other languages are derived from the approved English wording later; `wording_for` refuses a language
without wording.

In the timeline `timeline.place` puts the spoken CTA as a block of its own after the last block of the chosen beat: everything later moves back by the CTA's length,
nothing is cut or overlapped, and picture-only reminders and later windows use the shifted times. The pictures under a CTA are the pictures of the beat before it, continued.

## Animation (`overlay.py`)

A card drawn by the film renderer (`render/engine.py`, after the corner logo): the language's logo file, a large serif headline "Subscribe to <channel>", a thin gold line that
draws itself, and a short second line ("It's free"; "Your next film is waiting" at the end), on a soft feathered dark scrim so it reads over any picture. Slow
fade in and out (1.4 s), a 10 px rise while it fades in, no other movement, no sound, no flash; the pictures keep running. Sizes are fractions of the frame
height (headline 6.2 %, about 67 px at 1080p). The renderer reads `script["engagement"]["windows"]` = `[{start, end, kind}]` (from `timeline.place`); without it nothing is drawn.
Mirrored for right-to-left languages. It is composited into the frames (no separate alpha file), so there is no extra delivery step.

## Not done yet (honest list)

- The planner output is not yet written into the production script / narration timeline of a real film: the renderer reads it, the voice stage does not yet insert the block.
- The animation was judged only on a still and a preview over a neutral picture; not on a TV.
- The existing outro sign-off (`outro.json`: "follow me ... I'm Fereidun") overlaps the closing CTA; the owner decides which stays.
