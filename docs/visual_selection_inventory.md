# Visual selection: inventory of the existing visual production system

Written before the visual-selection layer (spec: `docs/visual_selection_spec.md`). Rule of the owner: PRESERVE AND EXTEND, NEVER REPLACE. Every row below stays available and
unchanged; the new layer (`app/documentary/visual_selection/`) only adds evidence-based, illustrative and symbolic reconstructions as one more option for segments where
nothing authentic and usable and no existing technique carries the narrative. `tests/test_visual_selection_regression.py` has one test per capability (column "Test").

## A. Techniques of the existing system (all kept unchanged)

| Capability | Files | What it does, when and how it is chosen, how it meets the narration | Reusable | Test (regression file) |
|---|---|---|---|---|
| Detective boards | `app/documentary/detective_board.py`, `app/documentary/detective/dispatch.py`, `app/documentary/detective/director.py`, `app/documentary/detective/board_state.py`, `app/documentary/render/cards.py` | Cards (person, time, event, object, claim, question) selected from the blueprint, linked by relations the blueprint states (contradicts, builds_on, same_person), placed on a board that is revealed card by card at the beat that tells the fact; localized titles; hold time follows reading time | yes, unchanged | `test_detective_board_is_still_a_tool_with_a_builder_and_a_schedule` |
| Portrait drawing animations | `app/documentary/drawing/plan.py`, `app/documentary/drawing/portrait.py`, `app/documentary/render/drawing_layer.py` | A pencil portrait of an approved photo is drawn over the film's pictures (corner window) and full screen in gaps; a person is drawn only after the narration names them (no spoiler); speed fitted to the gaps | yes (a film-level layer that runs over any picture, generated ones included) | `test_portrait_drawing_plan_still_runs_and_keeps_its_rules` |
| Dynamic information reveals synchronised with narration | `app/documentary/detective/timing.py`, `app/documentary/detective/narration.py`, `app/documentary/detective/pacing.py`, `app/documentary/voice_render.py` | Each reveal is anchored to words of the narration and resolved to seconds from the voice's own character alignment | yes | `test_reveals_are_still_resolved_to_the_words_of_the_voice` |
| Visualisation of contradictions | `app/documentary/graphics/conflict.py`, `app/documentary/detective_board.py` | Conflict page isolates the disagreement between accounts; the board links a contradiction card to the fact it contradicts | yes | `test_contradictions_are_still_a_graphic_and_a_board_relation` |
| Progressive evidence presentation | `app/documentary/graphics/engines/evidence.py`, `app/documentary/graphics/engines/trial.py`, `app/documentary/graphics/recap.py` | Forensic examination, evidence check and recap board present what an item shows, what it does not show, and what is established, step by step with cues | yes | `test_evidence_is_still_presented_step_by_step_by_the_engines` |
| Relationships between people | `app/documentary/detective_board.py` | `same_person`, `builds_on`, `contradicts` links drawn between board cards | yes | `test_relationships_between_people_are_still_board_links` |
| Highlighting important discoveries | `app/documentary/graphics/factcard.py` | Fact card emphasises one consequential fact | yes | `test_discoveries_are_still_highlighted_by_fact_cards` |
| Comparison of conflicting statements | `app/documentary/graphics/conflict.py`, `app/documentary/graphics/quote.py` | Side-by-side statements, exact quotes | yes | `test_conflicting_statements_are_still_compared_on_a_conflict_page` |
| Dynamic typography, animated text | `app/documentary/visuals/typography.py`, `app/documentary/visuals/shaping.py`, `app/documentary/render/engine.py` | Date, place, title, credit, label, subtitle and status layers in Latin and right-to-left scripts, composited by the renderer at the shot's time | yes | `test_typography_layers_still_render_in_latin_and_right_to_left_scripts` |
| Investigative graphics | `app/documentary/graphics/registry.py`, `app/documentary/detective/tool_catalog.py` | Nine graphic kinds (document, conflict, timeline, recap, headline, quote, forensic, evidence_check, fact_card) and the board, offered to the Detective Director with the investigative job of each | yes | `test_all_investigative_graphic_kinds_are_still_registered` |
| Document and evidence presentation | `app/documentary/graphics/document.py`, `app/documentary/graphics/headline.py`, `app/documentary/mvp/evidence.py` | Highlighted passage of a real document, reported headline framing; only passages that exist in the source text | yes | `test_documents_and_evidence_are_still_presented_by_their_cards` |
| Timelines | `app/documentary/graphics/timeline.py`, `app/documentary/detective/timeline_cards.py` | Cards from the case's dated events, no model call, shown after the beat that tells the last event | yes | `test_timeline_cards_are_still_made_from_dated_events` |
| Maps | `app/documentary/zoom_map/`, `app/documentary/visuals/maps.py`, `app/documentary/visuals/generated.py`, `app/documentary/mvp/crime_scenes.py`, `app/documentary/graphics/mappanel.py` | Zoom maps from open data, a map of each crime scene, geocoding with stage retries; never replaced by another picture on failure | yes | `test_zoom_maps_and_geocoding_are_still_available` |
| Suspense-driven information release | `app/documentary/visuals/spoilers.py`, `app/documentary/mvp/direct.py`, `app/documentary/mvp/needs.py` | Reveal graph and reveal firewall: nothing is shown before the beat that reveals it; custody/court material held back | yes | `test_reveal_firewall_still_holds_back_what_the_story_has_not_told` |
| Visual effects and transitions | `app/documentary/render/engine.py`, `config/parameters/documentary.json` (motion) | Crossfade, fade through black, cut; Ken-Burns style motion with a limit on repeating one pattern | yes | `test_transitions_and_camera_motion_are_still_configured_and_applied` |

## B. Further existing capabilities (not on the owner's list)

| Capability | Files | Role | Test |
|---|---|---|---|
| Other people's marks cut away from pictures and clips | `app/documentary/mvp/overlays.py` | vision scan, 16:9 crop free of logos | `test_overlay_marks_are_still_cut_away_from_pictures` |
| Repetition limits and usage tracking | `app/documentary/visuals/usage.py`, `app/documentary/production/critics.py`, `app/documentary/production/picture_rules.py` | per-category picture limits, reuse reasons, rhythm, template repeat, honesty (illustration needs its label), rights, reveal | `test_picture_repetition_limits_and_usage_tracking_are_still_there`, `test_existing_critics_still_flag_an_illustration_without_a_label_and_unclear_rights` |
| Illustration label and credit overlays | `app/documentary/production/script.py`, `app/documentary/visuals/generated.py` | localized label while an illustration is on screen; credits | `test_existing_illustration_label_and_credit_overlays_are_unchanged` |
| Rights classification | `app/documentary/visuals/rights.py` | owned, licensed, public domain, creative commons, editorial review, permission, unknown, do not use; `usable()` with the render profile | `test_existing_rights_rule_is_untouched_by_the_stricter_selection_gate` |
| Main Visual Planner (needs, verify, research, direct, coverage) | `app/documentary/mvp/needs.py`, `app/documentary/mvp/verify.py`, `app/documentary/mvp/research.py`, `app/documentary/mvp/direct.py`, `app/documentary/mvp/coverage.py` | the existing visual intelligence the new layer extends | covered by the existing `tests/test_mvp_*` suites |
| Detective Director registry of tools | `app/documentary/detective/tool_catalog.py`, `app/documentary/detective/dispatch.py` | board, map, graphics and photo as selectable tools | `test_graphic_cards_and_engines_are_still_one_registry_each` |
| Shorts pictures | `app/shortform/short_pictures.py`, `app/shortform/clip_pictures.py` | Shorts reuse the film's approved pictures | `test_shorts_still_take_their_pictures_from_the_approved_film_pictures` |
| AI disclosure | `app/shortform/gates.py`, `app/shortform/host_led_disclosure.py`, `app/youtube_publishing/client.py`, `config/youtube_publishing.json` | Shorts disclosure gate; YouTube `containsSyntheticMedia` (true for every film) | `test_ai_disclosure_gate_of_shorts_and_youtube_flag_are_unchanged` |
| Host, opening block, covers, music, drama, chapters, logo sequence | `app/documentary/host.py`, `app/documentary/opening_block.py`, `app/covers/`, `app/documentary/chapters.py`, `app/documentary/render/logo.py` | outside the picture-selection decision; untouched | not touched by this change |

## C. Image generation that existed before this layer
`app/covers/images.py` (`paint`: one image from the gateway's image model, budget check before every attempt, every attempt recorded in `cover_images`, every success booked in the
ledger as an estimate), used by covers and the opening block; `app/providers/image/apimaster.py` (provider); `config/parameters/covers.json` (`scene_image`). The new layer calls
`paint` unchanged. There was no scene generation for the film body before, no AI video provider, and no per-segment category/label/continuity metadata.

## D. What the new layer adds (additive)
`app/documentary/visual_selection/`: `decision.py` (hierarchy, speaker order, keep-current, combinations), `rights_gate.py`, `labels.py`, `continuity.py`, `scene.py`, `cost.py`,
`reconstruct.py`, `inspector.py` (hooked into `production/critics.py` with one added line), `plan.py`, `report.py`; config `config/visual_selection.json`; prompt
`prompts/documentary/visual_selection/reconstruction_image.md`.

## E. In the production flow (since the gap-fill wiring)
`mvp/pipeline.py::stage_direct` asks `visual_selection/fill.py::fill_gaps` for the English film's bare stretches (the planner's `gaps`, after the approved pictures, the moment clips
and the topical matches were tried) and before any picture is repeated from the neighbours. The generated situation pictures (never a person) become approved candidates of their beat on the
shared needs plan, so the director places them by its own rules and every other language, which shows the English film's material, gets the same pictures. Nothing the planner placed
(boards, maps, timelines, cards, portraits, documents, authentic photos) is removed. Cost: one picture per `motion.max_map_seconds` of bare time at most `fill.max_images_per_beat` per
beat, each booked in the case ledger under `image:reconstruction`; a budget stop ends the run cleanly after the finished pictures were attached.
