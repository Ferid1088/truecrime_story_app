# Audience Engagement Engine (the subscribe call-to-action)

Owner order 2026-12-08. Channel facts: 83.8 % of watch time is on TVs, the audience is mostly over 55. So: calm, large, readable, no hype. The call-to-action
(CTA) is a short, personal word from the narrator to the viewer, never an ad block, and it never disturbs the story.

Code: `app/engagement/` (settings, planner, timeline, voice, overlay, preview). Config: `config/parameters/engagement.json` (every number and every wording).
Tests: `tests/test_engagement.py`. Samples for the owner: `scripts/engagement_demo.py`.

## What a film gets (owner decision 2026-12-08, config `window`)

One call-to-action per film: the narrator's spoken CTA together with the discreet animation, as one block (see below), best moment such that the whole block lies between minute 10 and minute 20 (absolute
minutes). No early or late reminder, no closing CTA; the end of the film (`outro.json`, the sign-off) is not touched.

- If no line in the window is allowed, the window widens a minute at a time, never beyond `widen_limits_minutes` (8 to 22).
- The window never reaches closer to the end than `min_distance_from_end_seconds`; a film of 12-20 min gets the window cut to its length.
- A film shorter than `min_film_minutes` (12) gets none, and the plan says so.

## How the planner chooses (`planner.py`)

Input: the story's own map, made when the story was analysed. The editorial blueprint's beats carry, per beat, purpose, emotional load, mystery intensity,
the questions it opens and answers, and the pause after it (all judged by the blueprint model); the audio plan carries the cue after each beat (chapter break,
silence, sting, emotional moment). No new model call and no new agent: the judgement of the story is read, not repeated. Beat times come from the rendered
narration timeline when it exists, else from the words.

A CTA sits only on the line between two beats. For every line inside the window:

1. Hard refusals (config `rules`): the beat before is a hook, reveal, time-jump (`timeline`) or chapter-end beat; the beat after is a reveal (build-up) or a
   time jump; the story holds a dramatic or silent pause there; a cliffhanger (the beat before is at high mystery and leaves a question open); an emotional scene (high emotional load before) and a tension peak (high mystery with at least medium emotion).
2. Score of the lines left: a natural transition (transition beat, chapter-break cue, act boundary), calm before (low emotion, low mystery), a question just
   answered, a short pause, nearness to the centre of the window.
3. The best line wins.
4. No allowed line: the window widens inside its limits; still none: the film gets no CTA and the plan says so. A CTA is never forced.

`EngagementPlanner.check` tests the placed moment against the same rules again (for a plan on a story that changed since).

## Audio (`voice.py`, `timeline.py`)

The narrator is the language's voice from `audio.json` (Bill for all languages), with the narration's style `v3_neutral` and its loudness (two-pass, -16 LUFS, -1.5 dBTP). A wording is paid once
per language: the take on disk (`data/engagement/<lang>/<wording>__<hash>.wav|mp3|json`) is named by a hash of text, voice, model, settings, seed and loudness; a
changed text is a new take, an unchanged one is never paid again. The cost is the channel's, not a case's (not booked in a case ledger). Wordings are listed per language
and the planner varies them (spoken: A, B, C). Other languages are derived from the approved English wording later; `wording_for` refuses a language
without wording.

In the timeline `timeline.place` puts the spoken CTA as a block of its own after the last block of the chosen beat: everything later moves back by the CTA's length,
nothing is cut or overlapped. The pictures under a CTA are the pictures of the beat before it, continued.

## Animation (`overlay.py`)

A card drawn by the film renderer (`render/engine.py`, after the corner logo): the language's logo file, a large serif headline "Subscribe to <channel>", a thin gold line that
draws itself, and a short second line ("It's free"), on a soft feathered dark scrim so it reads over any picture. Slow
fade in and out (1.4 s), a 10 px rise while it fades in, no other movement, no sound, no flash; the pictures keep running. Sizes are fractions of the frame
height (headline 6.2 %, about 67 px at 1080p). The renderer reads `script["engagement"]["windows"]` = `[{start, end}]` (the CTA's start and its end); without it nothing is drawn.
Mirrored for right-to-left languages. It is composited into the frames (no separate alpha file), so there is no extra delivery step.

## Order with the logo sequence and the detective board

Rule (owner, 2026-12-08): the detective board never comes before the channel logo sequence (title card with the intro's music, intro video, logo still) has ended.

- Cause: a board appearance starts where its beat has been spoken. When a card sits on the cold-open beat (the first beat), its appearance starts exactly where the
  cold open ends, which is where the title card and the logo are placed, and `_carve` put the board over them (shown with a what-if card on case 448's first beat: the
  board started at 44.0 s, the title card at 45.1 s and the logo sequence ended at 53.1 s).
- Fix (generic, deterministic): `board_schedule(cards, spans, logo_end)` skips an appearance due before `logo_end` plus `detective_board.min_gap_after_logo_seconds`
  (config, 2 s); its notes join the next appearance. The production script passes `logo_sequence_end(shots, intro)`, the toolkit's film timeline passes the same
  limit (an estimate from the first beat's end), and the script stops with an error if a later repair ever breaks the order (`board_before_logo`).
  A film whose logo plays before the first word or after a host opening is not affected: everything of the story comes after it.
- The call-to-action keeps out of both: `busy_stretches` lists the logo sequence and every board appearance (scheduled as the script pins them) and the planner
  refuses a line inside one; `check` refuses an old plan against them.

## Wired into the film (2026-12-08)

- **Wording:** English is approved by the owner (config `wording.en.status: approved`): "We make these films slowly, and with care. If you would like to see more of them,
  subscribe to ClueVera. It costs nothing, and it helps us more than you might think." The card says "Subscribe to {brand}" / "It costs nothing". The other seven production languages are derived
  from it (`derive.py`, `scripts/engagement_languages.py`: the native writer role `opening_native_writer` with `prompts/engagement/native_cta.md`, then a back-translation by a second call
  that never sees the English) and stored as `derived_pending_owner_check`; each names its own channel (Fallspur, Tras la Pista, ...), not ClueVera. A film uses a derived text only when the owner sets
  its status to `approved` (or `allow_unapproved_wording` is true); until then that film has no CTA.
- **Voice stage** (`VoiceRenderer.render`, whole films only): after the blocks are assembled, `EngagementStage.insert` reads the story's blueprint (or its master's), the audio plan cues and the board plan,
  plans the moment (the planner's rules, the logo sequence and the board appearances as busy stretches), splices the cached CTA wav after the pause that follows the chosen beat's last block, moves
  every later block, word, sentence and beat back by its length and writes `manifest["engagement"]` (placed, start, end, text, why, or the reason it was left out). A voicing that had to be paid is booked to the case (`tts:cta:<lang>`).
- **Script:** `script["engagement"]["windows"]` comes from the manifest; the opening block and the host opening move it with everything else; the renderer draws the card there.
- **Pictures:** a beat's window runs to the next beat's start (`beat_windows`), so the pictures of the beat before the CTA are held through it, with the existing 20 s limit on a still.

## The block (owner review of the English film v2, 2026-12-09)

Order built: [page turn] [the spoken CTA by the narrator] [page turn] [3 s of silence] [the story goes on]. (The owner's words, "at the beginning and at the end of the subscribe part (after the 3 seconds)",
could also mean the closing page turn comes after the 3 s; the default order above was built, which is one config change away: the silence and the sounds are separate pieces in `block.py`.)

- **Sound:** one soft paper page turn made once by the documentary's sound provider (`sound.py`, config `block.page_turn`: prompt, cut to its audible part with short fades, levelled to -18 LUFS with a true peak of at most -3 dB, i.e. softer than the voice
  at -16 LUFS), kept in `data/engagement/sounds/` and used by every film and language. A changed prompt or setting makes a new file by hash. Its cost is booked at the sound provider's assumed price (`sound:cta`, estimated).
- **Block:** `block.py` joins page turn, the language's cached voice (with its own 0.25 s lead and 0.35 s tail of silence), page turn and `block.silence_after_seconds` (3 s) into one wav per language (cached). The card is on from the start of the block to the end of the second page turn;
  the silence belongs to the block but not to the card. The spoken text is also a sentence of the narration, so the subtitles show it.
- **Planner:** it takes the real length of the block. A line is allowed only if the whole block (starting after the pause that follows the beat) lies inside minutes 10 to 20; only when no line fits does the window widen, a minute at a time, inside the documented limits (8 to 22 min). All refusals and the busy stretches (logo sequence, board appearances) are unchanged and now apply to the whole block.

## Not done / not verified

- The page turn and the block were measured (levels, silence, structure) but not heard by the author; the sound itself is a generated sound and needs the owner's ear.
- The music mix is made from the manifest's beat times after the CTA is in; a cue placed in the pause after that beat (a sting, a bridge) could sound under the CTA's first seconds. The mixer does not yet keep the CTA block free.
- Plan sentences are placed in a beat by fraction of its window: the beat before the CTA has a window that now includes the block, so its sentence-entity anchors (which picture shows which name) are stretched by the block's length.
- No real film was assembled with it: it was built on the real timeline of case 448's English narration (read only) and as a test snippet.
