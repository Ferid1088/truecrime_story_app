# Persian off, English titles first, names in the tags (owner order, 2026-12-08)

## What the owner ordered
1. No Persian (fa) story or film is created any more. English is created first and every other language is created from English. The Persian pipeline path, its worker/jobs and its Persian-only branches must not run.
2. Every gate that existed for Persian is removed. One new gate: the owner reviews the **English film title, Short titles and description** in the app; the other languages write their own native titles from the English ones only after the English ones are released. (Covers and cover texts are not part of it: the owner makes them and hands them to the app, owner order 2026-12-10.)
3. The hook, the opening, the pictures, maps and boards stay as they are. The shared picture/video approval (`/api/cases/{id}/mvp/visual-approval`) was never Persian-specific and stays.
4. The YouTube tags of every video carry the names of the case: the victim, the murderer (accused, suspect) and every other known label of the case ("Mountain Killer").

## How Persian is turned off (configuration, no code branch left to run)
Every language list in `config/` is the single source of truth, and the code reads only those lists. Persian was taken out of:

| Config | Value now |
|---|---|
| `parameters/autopilot.json` `autopilot.languages` | no `fa` (a run that was saved with `fa` leaves it out: `AutopilotRunner._still_selectable`) |
| `parameters/story.json` `multilingual.production_languages` | no `fa` (`spoken.languages`, `text_order`, `own_script_only` and `native_corrections.json` keep `fa` on purpose: the Persian audio drama writes its lines through the same native-speaker corrections; no case selects it for a film) |
| `parameters/documentary.json` `documentary.languages`, `language_order` (English first), Shorts `short_form.production.languages`, `host.meaning_check_languages`, `semantic_review.languages` | no `fa` |
| `parameters/identity.json` `creative_pack.languages` | no `fa`; `source_language` is now `en` |
| `parameters/language_pipeline.json` `language_agents`, `language_stages` | no `fa` entry; `agents.json` has no `language.rewrite/inspect/final.fa` roles |
| `cost_steps.json` languages, `publishing.json` `proofread_languages` | no `fa` |

Still in the code but unreachable for a new case: the Persian text helpers (numbers, pronunciation, Persian host writer prompts). They are not run, because no list names `fa`; existing Persian rows, files and published films are not touched and are still shown. Removing those files is a separate, larger clean-up and is not part of this change.

### Gates removed (all by emptying their config list, which is how they were switched on)
| Gate | Config key, now empty |
|---|---|
| Persian narration voice review (holds Persian before pictures and film) | `audio.json` `voice.review_languages` |
| Host voice, opening and clip reviews | `voice.host_review_languages`, `voice.opening_review_languages`, `voice.clip_review_languages` |
| Persian film render review | `main_visual_planner.json` `review.owner_review_languages` |
| Persian host videos only after voice approval | `documentary.json` `host.avatar_after_voice_approval_languages` |
| Persian Short voices approved before filming | `documentary.json` `short_form.production.voice_approval_languages` |
| Autopilot film approval list | `autopilot.owner_approval_languages` (already empty) |

UI: the "Farsi review" tab is gone, the "Persian Review" page is the "Title Review" page, the Persian companion text field of the Texts tab is gone, the needs-you links no longer point to a Farsi tab. The audio drama's own voice review (`audiodrama.review_languages`, in `audiodrama.json`) belongs to the audio-drama work and was **not** touched; its tab is now called "Audio drama voices".

## The English title gate
No new mechanism: the existing text gate (`app/covers/text_gate.py`) is generic per language and is now switched on for English.

- `covers.json` `covers.text_review_languages` = `["en"]`, `identity.json` `creative_pack.source_language` = `"en"`.
- Autopilot titles phase (`AutopilotRunner._titles`): English titles and the two Shorts' titles are made first and alone (`pack.ensure`). Every other language waits until each English text passed the code checks (`text_gate.refusal`) and the owner released it (`pack.settled_source`), then writes native versions of them (`covers/source_texts.py`, role `texts_source_writer`, prompt `titles/source_writer.md`).
- Any change to an English text voids the release. No cover or cover text exists in the app any more, so no cover waits for the release (a release made while cover texts were still reviewed stays valid while the titles are unchanged).
- Where the owner works: sidebar **Title Review** (`/title-review`; API `GET /api/title-review/cases`, `GET /api/cases/{id}/title-review`, `POST /api/cases/{id}/title-review/approve`), and the Texts tab of the case (`/api/cases/{id}/texts/en...`, release, take back). Approving releases the English texts and writes the other languages from them in the background.
- Cases whose other-language packs already exist are not asked again (`pack.has_pack`).

## Tags (hidden YouTube keywords)
`app/tags` already builds a dossier per case and language (case record, aliases, people, verified facts). New:
- `config/parameters/tags.json` `required_names` (`sources`: `case.people`, `case.aliases`; `skip_markers`: entries that are a role, not a name).
- `dossier.required_names(case)` lists them; they go to the model as `must_tag` (prompt `prompts/tags/tag_generator.md` rule 3: victim, every accused/convicted/suspected person the facts name, every known label, each as a tag of its own, name only).
- `validate.check` reports `missing_known_name` (error) for every such name that is not a tag (accent- and case-insensitive); the generator's repair round sends it back; an owner list without it cannot be approved. A tag that equals a known alias of the case ("Mountain Killer") is a name and is not an accusation; "Mountain Killer confessed" still is one.
- Source of the names: the case record (`cases.people_json` from discovery, `cases.aliases_json` from discovery and research). No role is guessed in code: the model identifies victim and perpetrator from the verified facts, code only checks that every listed name is present.
- **Spoiler rule kept:** tags are the hidden keyword field. The visible description and its hashtags still follow `description.json`/`youtube_description.reveal_issue` (no culprit, no outcome) and are not changed; no name is added to them.
- Not done: Short/Facebook/Instagram "keywords" of the Publishing Plan (`publishing/intelligence`) are written by a different agent and do not use this dossier; they are unchanged.

## Later order (2026-12-09): the other languages adapt the English spoken text
See "Adapted languages: no story of their own" in `docs/production_dependencies.md`. Persian stays off; the other seven languages write no story of their own.
