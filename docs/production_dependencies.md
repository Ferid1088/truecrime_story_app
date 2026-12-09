# Production dependencies, limits and caching

This describes what the code does today (checked 2026-11-18; Persian switched off and the English title gate added 2026-12-08, see `docs/persian_off_and_english_title_gate.md`), not an ideal workflow. Tests that prove it: `tests/test_parallel_production.py`, `tests/test_visual_gate.py`,
`tests/test_elevenlabs_requests.py`, `tests/test_image_requests.py`, `tests/test_asr_workers.py`, `tests/test_orchestrator.py`, `tests/test_autopilot_runner.py`, `tests/test_language_pipeline_flow.py`.

## The rule

Research sources may be in any language. Research synthesis, fact verification and the master story target one English master story. No other-language narrative or voice-ready
text starts until the English final story has passed its quality gate (`LanguagePipeline.run_case`: the other languages run only from the approved English final). After that every
selected language gets its film text in parallel. The gate is the English FINAL STORY. **Languages other than English are adapted, not written anew (owner order 2026-12-09, `film_adaptation.enabled`):** in the spoken stage (`spoken:<lang>` of the film job) the language's spoken version is made from the English spoken version of the same blueprint, which already carries the first-person turns (`FilmAdaptation`, `app/audiodrama/film_adapt.py`): the same beat ids, paragraph counts and people on the same paragraphs, native wording, checked for lost names, digits, calques, the craft rules, the turn rules (no perpetrator voice, no grief label, hesitation sounds of the language) and the Poirot rule; the English branch of the job runs first and an adapted language waits for it. No research, story plan or fact verification is repeated, and no case silently falls back to its own text: a missing English source stops that language's stage with the reason; the own-text path exists only behind `film_adaptation.enabled` false. The people of an adapted film are cast from the language's own voice pool (casting allocator: gender, age, tone) and spoken through the audio-drama stack (`film_voices.py`); the narrator stays Bill. The English film is not a gate (`mvp.review.require_english_first` is a legacy
switch and is off).

## Dependency graph

`[H]` = mandatory human gate. `(a)` = automatic validation. Boxes in the same column run at the same time.

```
 research (any-language sources, once per case)                                   Autopilot phase "research"
        │
        ▼
 (a) evidence readiness ──► English master draft ─► (a) audit ─► (a) draft review ─► draft approved
        │                                                                                │
        ▼                                                                                ▼
 English final story  ◄──────── rewrite ─► inspect ─► final ─► (a) verify/fidelity/length gates ──┐
        │            ENGLISH FINAL-STORY GATE (the first and only text gate)                      │ a failed English final starts no other language
        ▼
 English spoken text (voice-ready, first-person turns) = the first step of the English film job; the other languages write NO story of their own (owner order 2026-12-09)
 ┌──────── every other language adapts the English spoken text natively, in parallel, inside its own film job ───────┐
 │  de      ar      es      it      fr      pt      tr      (the English spoken text is the source; Persian is off)          │
 └───────┬────────┬────────────────────────────────────────────────────────────────────────────────────────────────┘
         │ each language, the moment the English spoken text with its turns exists (autopilot tick, 3 s):
         ▼
 one film job per language (DocumentaryJob). Inside a job:
   ┌─ voice-ready text ─► performance ─► VOICE  [slot voice_stage 9] ─► [slot elevenlabs_tts 4 requests] ─► (a) listening check [asr 1] ─► mix [mix 1]
   ├─ host text/media (parallel with the voice)
   └─ shared picture work: English job searches/verifies pictures; every other language uses the English plan's approved items (mvp/reference.py)
                    │
                    ▼
        [H] CASE-LEVEL PICTURE/VIDEO APPROVAL (mvp/visual_gate.py) ── one owner decision for the whole case, voided when the approved items change
                    │  (English job also stops once for the owner's picture review and cut review before this)
                    ▼
   direct (mvp_direct) ─► portraits ─► zoom maps ─► production script ─► critique ─► coverage ─► RENDER [slot render 1] ─► (a) review checks
         │  per language, as soon as ITS OWN inputs exist (no language waits for another language's film):
         │     titles ◄── the language's approved final text (+ the case); all but English also wait for [H] the release of the ENGLISH title and cover texts   hooks/metadata inside the titles and film description steps
         │     Shorts  ◄── the language's FINISHED film (its cuts, voice and timing)   → script + render per Short, cover review, spoiler protection
         │     dry-run publish queue ◄── film rendered + titles + Shorts settled (done/skipped)   (`sent: false` always)
         ▼
 Publishing Studio: plan (AI plan: only on the owner's Generate click) ─► [H] content approval ─► [H] publication approval (hash + expiry) ─► Emergency Stop check ─► publisher
                    automatic publishing: ON since 2026-11-22 (`automatic_publishing.enabled`) on Facebook, YouTube and Instagram (TikTok has no publisher), and only what the owner approved in the plan (`approval.default_approved` is false: nothing is approved by default); public posting: ON (`facebook.allow_public_publish`); YouTube uploads go private and are made public after processing (`upload.public_after_processing`; Google may keep them private until its API audit)
```

### What runs together, what waits

| Runs concurrently | Waits for |
|---|---|
| Story text | English only: the English final story. The other languages write no story (`story_languages` leaves out every adapted language) |
| Spoken text of a language other than English | The English spoken text with its first-person turns (`source_spoken_ready`); it is adapted natively inside that language's own film job (`FilmAdaptation.adapt`); a failed adaptation stops only that language's job |
| Voice of every language (up to 9) | Its own spoken text (English: from the final story; others: the adapted one); no voice approval gate |
| The film jobs of all languages (cap `jobs` 9, admitted by the machine guard) | English: its approved final. Others: the English spoken text exists (they are made from the English final as master, with its blueprint, audio plan and pictures) |
| Film direction/render of a language | Case-level picture approval |
| Audio drama | Its own version (kind `drama`, written from the approved plan and the English final). **Gate [H]: the owner's voice review in the app (documentary page > Audio drama voices tab, `audiodrama.review_languages`)**: the lines are the blocks, the dry takes are take 1, a correction voices one line; "Approve the drama voices" records the takes he heard. `DramaProduction.render` (`scripts/audiodrama_render.py --drama-version`) is refused without that approval and when a take is not the one he heard; any change reopens the review. Nothing is mixed or generated before |
| Titles of a language | Its own text (English: its approved final; others: its adapted spoken version; not its film). **English first (owner decision 2026-12-08, replacing the Persian-first rule of 2026-12-01):** the English film title, film cover text and every Short's title and cover text are made first and alone and shown to the owner (Title Review page; `covers.text_review_languages` = ["en"], `creative_pack.source_language` = "en"); no English cover is made before his release, and every other language's titles and cover texts are written as native versions of the released English texts only after it (`pack.settled_source`) |
| Shorts of a language | Its finished film (the clips are cut from it; the script uses the words actually spoken there) |
| The dry-run publish queue of a language | Its rendered film, its titles, its settled Shorts |
| Real publishing | The Publishing Plan approvals in the Publishing Studio; nothing in the Autopilot publishes |

Story approval, the English title release, the picture approval and a film's approval are never permission to publish.

### Barriers removed, delays removed, what is left
- **Removed:** the Autopilot no longer stops after the films phase until every film is done. Titles, Shorts and the dry-run publish queue work on each language that is ready (`AutopilotRunner.advance`; the legacy English-only wave, `require_english_first`, still holds them back).
- **Removed:** the 20-second Autopilot tick (now `autopilot.tick_seconds` 3) and the fixed 20-second gap between film starts. The machine guard now holds back the expected memory of films that just started for `orchestrator.settle_seconds` (20 s) and admits the next film at once when memory, load and providers have room: nine films that fit start in one pass.
- **Not done: Shorts text and editorial planning before the film.** The Shorts pipeline is built on the finished film: moment selection runs per film job, the script writer is given the words actually spoken in the chosen stretch (`_cues_for` the rendered film), and the clips are cut from the render. Writing hooks and scripts earlier would change what the writer sees and the spoiler/fidelity checks that depend on it, so a Short is planned when its language's film is finished, but never waits for another language.
- **Left:** the Autopilot still re-reads the database every 3 s instead of reacting to events; film jobs finishing in the worker are noticed at the next tick.
- Rendering is one at a time (`render` 1): measured, see below.

## Limits audit

Classes: **provider quota** (stated by the provider), **measured** (measured on this Mac Studio), **guard** (correctness or data integrity), **old-Mac** (an assumption of the previous machine), **unverified** (a configuration choice nobody verified).

| Limit | Value | Class | Notes |
|---|---|---|---|
| `voice_stage` | 1 -> **9** | old-Mac | Serialized all narrations of all languages. Now one per language. |
| `jobs` (film jobs at once) | 5 -> **9** | old-Mac | Would have queued languages before their voice. The machine guard still admits jobs only while memory and load have room. |
| `elevenlabs_tts` | 4 | provider quota (from a code comment: the plan allows 5; not re-verified today) | Extra requests queue. A 429 halves the limit and it recovers. Kept at 4 until the account's allowance is verified. |
| `elevenlabs_sound` | 2 | unverified | |
| `asr` | 1 -> **4** | **measured** | Local faster-whisper on the CPU. One transcription uses 4 of the 20 cores. In one process with `num_workers` = threads: model `small` 9.1 -> 19.1 audio-s per s (4 workers, 2.1x, 2.4 GB), `large-v3-turbo` 6.0 -> 17.3 (2.9x, 3.4 GB), same text as a single run. With `num_workers` 1 four threads gain nothing (9.0), so the limit and `asr_check.workers` (4) move together. Separate processes: more than 4 runs get slower (8 runs: 14.5 vs 18.8). |
| `mix` | 1 -> **9** | **measured** | The app's own ffmpeg mix + two-pass loudness + mp3 on 30 minutes of narration: 78.8 s alone, 81.3 s with 3 at once, 84.0 s with 9 at once; 73 MB per process (`scripts/bench_mix.py`). Single-threaded streaming filters: one per language costs nothing. |
| `render` | 1 | **measured** | One libx264 encode already uses all 20 cores. 1 to 6 parallel encodes give 5.0 to 5.5 video-seconds per second. The real renderer's filters were not profiled (needs a real render). |
| `llm` 10, `vision` 4 | | unverified | Shrink on 429/503. No `Retry-After` header is read for these. |
| `downloads` 4 | | unverified | |
| `image` (covers, opening pictures, host looks) | none -> **2** | unverified (the gateway publishes no image quota; conservative) | One gate for every image request: extra requests queue; a 429 or an overloaded gateway halves the limit (it recovers) and its `Retry-After` is honoured before the next attempt (capped by `scene_image.max_retry_after_s`, 60 s); the budget is checked before every attempt; a request that was sent and not answered is marked as possibly billed in the attempt's recorded error and logged; the limit shows in the orchestrator monitor. |
| Governor: free memory 2 GB, 2.5 GB per film, load 1.5 per core, 20 s settle window | | guard; the per-film memory is an estimate | The settle window is not a wait: it only holds back the expected memory of a film that has just started. |
| Autopilot tick | 20 s -> **3 s** | recovery and polling interval | Cheap database reads only; newly ready work is noticed within 3 s. |
| Brave `search_min_interval_s` 1.0 | | unverified plan limit | Brave's `Retry-After` is read. |
| YouTube Data API quota | | provider quota | Counted by the app. |
| Meta Reels per 24 h (30) | | configured | |

## Caching and repeated paid calls

| What | Mechanism | Evidence |
|---|---|---|
| ElevenLabs speech | Per block, keyed by content (text, voice, settings): a block that exists is never requested again, also after a restart | `tests/test_voice_render.py` (edited block only) |
| Language pipeline stages | Each stage is its own row; a rerun resumes without calling a stage that has its row | `test_a_rerun_resumes_without_calling_a_stage_that_has_its_row` |
| Film jobs | A resumed job keeps its finished stages | `test_a_resumed_job_keeps_its_finished_stages...` |
| Autopilot | One job per language; a new runner (worker restart) makes no second job and launches nothing twice | `test_a_restarted_runner_makes_no_second_job...` |
| HeyGen | The job id is stored with the voice checksum; a scene with a job is not submitted again | `host_scenes.py` |
| Opening music | Library of tracks; the cost is booked once per track | `music_cost.py` |
| Web pages, searches | 7-day fetch cache, search ledger | `config/connections.json`, `visuals/search_log.py` |
| LLM prompt caching | `cache_control` for claude-sonnet-5-5, `prompt_cache_key` for gpt-6.1-sol, none for gpt-5.6-luna (not assumed) | `config/models.json` |

### Uncertain outcomes (no exactly-once claim)
- **ElevenLabs:** the provider documents no idempotency key that we use. A request that was sent and got no answer (timeout, read error) may have been billed. It is retried, and
  the block's saved metadata now records `uncertain_prior_attempts` and a warning is logged, so the possible double charge is visible (`tests/test_elevenlabs_requests.py`). A clear refusal (429) is not counted.
- **Worker restart during a request:** a request in flight when the worker stops is lost, and the restarted job asks again. The cache protects every block that finished.
- **LLM:** failed attempts are booked with their tokens as discarded; a call in flight at a crash is not recorded.
- **Image generation:** same rule as speech: a request that got no answer may have been billed; it is marked and logged, and the next attempt is a new request (no idempotency key is documented).
- **Not done:** reading `Retry-After` for LLM providers, and a per-provider daily budget table.
- **Worker restart (verified on PostgreSQL with scratch jobs):** a job whose worker died is requeued up to `job_max_auto_resumes` times, then left `interrupted` for a person; its finished stages stay `done` and only the running one is redone; completed and cancelled jobs are untouched.

### Shorts are told for the Short (decided 2026-11-24)
- **Structure (15 to 17 s, changed 2026-11-24 from 10 to 12 s):** like the film's opening: a hook, a few tense sentences about a gripping moment of the story, and the channel's invitation to the full story. The narrator speaks all of it over slowly moving approved photographs of the case (`short_pictures.py`: every picture has at least one woman's face, found by the cover rule's vision check; a photograph too small to fill the frame is shown whole over a blurred copy of itself); a music bed from the short-clip library lies under the voice; the subtitles are cut from the real word times of the voice. No film footage, no avatar. The owner's theme rule (erotic, sexual, betrayal; paranoid tone) applies to hook and body.
- **Hook:** written by the same director as the film's hook (`OpeningWriter.short_hooks`, role `opening_director`, prompt rules 13 and 14), a different hook for every Short of a film. The English hooks of a case are made once and kept (`app_settings` key `shorts:hooks:{case}:{story version}`, `app/shortform/hooks.py`); a Short of any language writes the hook at its place again in its own language.
- **Invitation:** fixed text per language in `short_form.voiced.invitation` ("click the link, and I will tell you the whole story" in each language's own manner); never written by the model.
- **Length gate:** estimated from the words (the speaking rate divided by the voice's local speed), then measured on the real voice (`pipeline._voice_script`). Outside `short_form.production.min_seconds` to `max_seconds` the writer gets the measured seconds and the words it should have, up to `max_redos` times. The platform minimums in `short_form.distribution` were lowered to 10 s for this (Facebook documents 3 s; the other minimums are our own targets, not platform rules).
- **No auditor (decided 2026-11-24):** a Short has no independent truth auditor; the writer sees the film's spoken text, claims and allowed reveals, and the code checks language, hook length and the measured voice length.
- **Known limit:** the voice of Arabic and Persian runs longer than the estimate, so those languages need more rewrites and some Shorts end skipped or failed after the redos; they can be started again.

### The Studio plays the Shorts that were made (decided 2026-11-24)

The Publishing Studio reads the case's short clips (`short_clips`, C1 to C5 per language). Each finished Short (`rendered_shorts`) becomes the newest version of the clip at its place in the film
(`app/shortform/studio_clip.py`: C1 is the first Short in the film's order), with its own hook, body, invitation and its video, so the Studio plays and publishes the file that was made.
`studio_clip.sync_case(db, case_id)` does the same for Shorts made before this. A clip slot that no Short fills (none now: a film has five Shorts, `short_form.production.target_count`) keeps its text and has no video, so the Studio shows
"No preview" and blocks its publication.

**The Studio's texts follow the Short.** A Short that becomes a clip version has no title, and the cover text of its place still belongs to the clip it replaced. `studio_texts.ensure` (called by the Short job right after
`studio_clip.sync`) writes both from the Short's own words: the title to the title standard (`publishing/hook_titles`), the cover text through the theme writer, each judged against the owner's theme rule. A text that
cannot be made raises (the job fails, the video and clip stay); an approved or owner-written cover keeps its text and is logged. English texts that change void the owner's release.

**Research languages.** A case is researched only in the languages the owner ticked in the Discover tab when the case was found (kept in the discovery job's input; `services/research_scope.languages_for`), in the order ticked; a case that did not
come from Discover is researched in its own language alone. There is no fixed list of research languages in the config (`multilingual.research_languages` was removed), so a worker that is already running a research job finishes it
with the languages it started with.

## The outcome is withheld (owner rule, 2026-11-26)
The first act of a story never tells who did it, an arrest, a charge, a confession, a plea, a verdict or how the victim ended, and never hints at it ("years later"); a solved case tells it late, in the act planned for it, with how it was reached.
Enforced in the prompts only (`prompts/agents/story/design.md`, `language_pipeline/draft_writer.md`, `en/rewrite_writer.md`, `en/final_writer.md`; the English inspector flags a break as a high item) and by the opening strategies in `config/parameters/story.json` (the verdict-first strategy `courtroom_outcome` is removed). Case 444's first text opened on the plea, which is why the rule exists.

## One picture approval (owner rule, 2026-11-27)
The owner approves the case's pictures and videos once (`/api/cases/{id}/mvp/visual-approval`). After that nothing asks again: a changed package (a picture added, replaced or withdrawn, a new story plan) is reported as `changed_since_approval` and does not close the gate, the trimmed-and-cut review (review 2) is gone, and a language's plan counts the case approval as its review 1. Withdrawing the approval stays the owner's own act. Missing pencil portraits still stop a film, since that is a gap, not an approval.

## Adapted languages: no story of their own (owner order, 2026-12-09)
After the English final story passed its gate, only the English spoken text is written. Every other language (config `audiodrama.film_adaptation.languages`: de, ar, es, it, fr, pt, tr) adapts it natively; Persian is off.

| Step | Now |
|---|---|
| Language story (draft, review, critique, final approval per language: `LanguagePipeline.run_case` for the other languages) | **Removed** for an adapted language (`runner.story_languages`); the texts phase waits for the English final only |
| Editorial blueprint, audio plan, pictures, board, maps of a language | **Shared**: the English blueprint structure, plan and approved picture package (an adapted language's film job has the English final as its master, `jobs._adapted_from`) |
| Spoken text of a language | **Adapted** from the English spoken text with its turns, inside the language's film job (`FilmAdaptation`); same beat ids, paragraphs, people and facts, native wording; its own checks and the safety gates (`film_integrity`: disclosure first, no withheld name before its act) stay |
| When a language's film job starts | When the English spoken text with its turns exists (`runner.source_spoken_ready`), all languages in the same pass; the job's first step is the adaptation, so the film's voice step starts once the adapted text passed its checks |
| Titles, tags, descriptions, chapters, Shorts of a language | Read the language's own text: the adapted spoken version (`runner.own_text_ready`); titles and cover texts still wait for the owner's release of the English ones |
| Failure | A failed adaptation fails only that language's job (a `film_stopped` need for that language); the others go on; nothing falls back to an own story |
| The switch back | `audiodrama.film_adaptation.enabled` false: every language writes its own story again from the English final (the old path); default on |
Tests: `tests/test_autopilot_adapted.py` (ordering and isolation); the old path is tested in `test_autopilot_runner.py` and `test_parallel_production.py` with the switch off.
The manual route `POST /api/cases/{id}/documentary/jobs` for an adapted language picks no final by itself (it has none): pass `final_version_id` of the English final; `create_job` accepts it for an adapted language only.
