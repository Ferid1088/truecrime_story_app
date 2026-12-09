# Character-driven Shorts: inventory and design (2026-12-08)

Owner task "Character-Driven Cinematic Shorts": two Shorts per documentary since 2026-12-09 (it was five), each cut from the documentary's own audio, each with at least one meaningful first-person character contribution.

## What exists today (read in the code, not assumed)
| component | file | reusable for this task |
|---|---|---|
| Creative pack: GPT-6 writes five single-narration Shorts per language, Luna rewrites | `app/shortform/pack.py`, `app/agents/shorts.py` | no: a Short is ONE newly written narration, voiced again; it is the "conventional summary" the owner does not want. Left unchanged. |
| Clip model, five parts (hook, context, detail, reaction, cta) | `app/shortform/clips.py` | no (text-based) |
| Voice, avatar, pictures, music, assembly | `clip_media.py`, `clip_video.py`, `clip_avatar.py`, `clip_pictures.py`, `clip_music.py` | partly: `clip_video.encode_args`, `loudness_filter`, `caption_image` reused; the avatar and picture steps are not |
| Delivery copy and platform check | `delivery.py`, `app/publishing/platform_specs.py` | yes (used unchanged for the example) |
| Publishing, film links, covers, disclosure | `publishers.py`, `publish_manifest.py`, `release_plan.py`, `config/publishing.json` | yes, by plan fields only (not wired, see limits) |
| Candidate gates (rights, disclosure, duration) | `selection.py`, `gates.py` | at publication time; not applied to the cut audio yet |
| Spoken invitation in the narrator's voice, cached | `app/engagement/voice.py` (`CtaVoice`) | yes: voices the invitation line, never paid twice |
| Multi-perspective story mode: speaker per line, cast plan, mix report with real take times | `app/audiodrama/perspective.py`, `parser.py`, `timeline.py`, `data/audiodrama/mpen/*` | yes: the only source of speaker metadata |
| Visual capabilities (detective board, portraits, reveals) | `app/documentary/visuals/*`, visual planner | in design; not attachable until a film has a visual timeline for the span |

## Where speaker metadata exists
Only in the multi-perspective story mode (the 5-minute English pilot of case 448 in `data/audiodrama/mpen`: 16 turns, 3 character roles, 5 character turns). The production films are single-narrator: no speaker, role or take-time metadata, and their audio is one narration file, so no character-driven Short can be selected from them today. Missing: (1) a production film made in the multi-perspective mode, (2) its speaker timeline in the `SpeakerTimeline` format (`app/shortform/character/timeline.py`, `save`/`load`), (3) the film's visual events with times, so a Short can reuse the boards, portraits and reveals of its span (`SpeakerTimeline.visual_timeline`), (4) a database record and publishing hand-off for a character Short (not built: nothing to store yet).

## What was added (package `app/shortform/character/`, config `config/parameters/character_shorts.json`)
- `timeline.py`: speaker-tagged turns on the mix clock; `from_drama` reads the drama's own files.
- `rubric.py`: the ten criteria of the owner brief scored 0..1 with notes; hard rule: at least one meaningful first-person character turn.
- `selection.py`: every run of consecutive turns with a character turn and 20 to 60 s (no turn is cut), exact search for the best set of up to five runs sharing no turn, differentiation check and drop, shortfall flagged with reasons.
- `plan.py`: the plan of a Short (turn ids, opening, ending, how each speaker is identified, disclosure, the invitation as the only generated narration, flags) and its derivation into another language from that language's own timeline.
- `render.py`: cut of the mix at turn boundaries, spoken invitation, burned-in speaker label, disclosure and words; encoded with `clip_video.encode_args` and `loudness_filter`.
- `scripts/character_shorts_pilot.py`: plan and example for the pilot, read only.
The existing Shorts path imports nothing from the new package (tested).

## Production wiring (2026-12-09, owner rule: two Shorts per film and language)
The package is now the production path for Shorts: `app/shortform/turns.py` reads a finished film's production script (subtitle cues with real times, speaker labels, beats) as a `SpeakerTimeline`, scores its runs with this package's rubric and
picks the two really different Shorts; `app/shortform/pipeline.py` cuts them (`turns_media.py`) from the film's own audio and closes each with the narrator's line to the full film and the channel (config `short_form.turns.closing`).
The old path (a newly written narration per Short, `OpeningWriter.short_hooks`, `shorts.write`, the word budget) is removed. Rules, the check for "really different" and the gates: `docs/production_dependencies.md`, section "Two Shorts per film".
`render.py` and `plan.py` of this package (the pilot example with a plain background) are not used by production. `count` in `config/parameters/character_shorts.json` is 2 and the selection window is 20 to 45 s.
