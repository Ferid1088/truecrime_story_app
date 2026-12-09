# Intelligent Visual Selection & Cinematic Reconstruction System (owner spec, 2026-12-08)

Owner's words, condensed without dropping a requirement.

## Objective
An intelligent visual decision system that decides, for every narrative segment, the most appropriate visual: engaging, cinematic, original
documentaries that do not depend on authentic case photos or third-party copyrighted material. AI fills visual gaps, never factual gaps;
factual accuracy, credibility and audience trust stay. Complements the multi-perspective narrative system; DO NOT change storytelling or
audio architecture. Investigate first (image research/collection, image generation, authentic photos, detective boards, portrait drawing
animations, document visualisation, maps/timelines, typography/on-screen info, visual planning, image animation, rendering, visual QC,
multilingual production, Shorts, copyright/transparency metadata). Preserve what works, reuse existing agents/models/services/renderers,
no needless rebuild.

## Decision per segment
What is communicated? Who speaks? Narrative significance? Is a specific visual necessary? Authentic material available, rights established?
Would an AI reconstruction improve comprehension/immersion? Would a board/timeline/document/map explain better? Is keeping the current visual
better than a new one? Never one new image per sentence; select by narrative meaning; every visual has a purpose.

## Categories
A Authentic case material (victim/suspect/investigator photos, buildings, locations, archival footage, official documents, court records,
verified evidence photos) — prioritise when identity of person/place/document/item matters; never assume online material is commercially usable.
B Evidence-based AI reconstruction (buildings, homes, streets, offices, courtrooms, police stations, interview rooms, vehicles, period
locations, non-graphic documented situations) from verified information; no invented significant details.
C Illustrative reconstruction (representative street for region/period, generic police office, courtroom, phone on desk, quiet interior,
person waiting, generic lab) — must not imply it reproduces the real place/event.
D Symbolic cinematic visualisation (empty chair, quiet street, rain on window, frame without identifiable faces, closed courtroom door,
phone by a window, empty waiting room) — avoid generic symbolism when a case-specific visual exists.
E Investigative visualisation (extend existing: detective boards, relationship diagrams, timelines, maps, document excerpts, contradictory
statements, verified evidence summaries, date/location cards, communication records, judicial developments) — must inform, not decorate.
F Artistic portraits: keep the existing portrait drawing system; use legally usable reference images; drawing a copyrighted photo does not
remove copyright obligations; with no verified reference photo never invent an identifiable portrait as the real person.

## Hierarchy (flexible, not mandatory)
1 verified legally usable authentic, 2 investigative visualisation, 3 evidence-based reconstruction, 4 illustrative reconstruction,
5 symbolic, 6 keep the current visual. Pick the category with the greatest narrative/visual value; authentic only if it explains best.

## Environments
Consider country/region, period, architecture, social context, season, conditions, technology, interior/exterior, culture. Distinguish
verified details / reasonable illustrative assumptions / unknown details; never present assumptions as fact; no anachronisms.

## People
Prefer indirect cinematic representation without authentic photos: silhouettes, back views, over-the-shoulder, wide shots, out-of-focus
figures, non-identifying close-ups, shadows, partly hidden faces — chosen by value, not mechanically. No invented recognisable faces of real
people without reliable references; no fabricated expressions/reactions/behaviour as fact; never portray an unconvicted person as guilty.

## Continuity
Consistent character appearance, clothing, architecture, interiors, vehicles, period, lighting, weather, recurring objects, colour grade;
reusable visual references for recurring places/characters; no inconsistent reconstructions of the same place without documented reason.

## Multi-perspective integration (reads speaker metadata; do not change visual on every speaker change)
Narrator: context environments, authentic photos, history, timelines, maps, establishing images. Detective: investigative environments,
verified documents, boards, evidence visuals, non-graphic reconstructions. Witness: visualisations of documented observations, relevant
environments, legal authentic locations, illustrative reconstructions. Forensic: non-graphic scientific visuals, labs, verified findings as
graphics. Judge/attorney: courtroom, court documents, verified quotes, judicial timelines. Family: legally usable personal photos, respectful
symbolic imagery, documented aspects of the person's life.

## Cinematic look
Coherent professional documentary aesthetic; avoid generic AI look, theatrical compositions, unrealistic faces/expressions, artificial
characters, stock-style irrelevance, horror aesthetics, gratuitous darkness, inconsistent styles, sensationalised victims, needless effects.

## Motion
Not every image becomes AI video. Prefer slow camera moves, zoom, pan, parallax, layered depth, focus transitions, subtle environment motion,
gentle light variation, transitions. AI video only when motion adds real storytelling value. Keep existing portrait animations, boards, graphics.

## Sensitive material
No explicit sexual assault, graphic violence, torture, mutilation, severe injury. Indirect, non-graphic storytelling (environments, empty
rooms, respectful portraits, investigative environments, neutral symbols, explanatory graphics). No invented visual evidence or unsupported
criminal action; respect victims and families.

## Transparency
Internal class per visual: AUTHENTIC_CASE_IMAGE, AUTHENTIC_ARCHIVAL_FOOTAGE, EVIDENCE_BASED_RECONSTRUCTION, ILLUSTRATIVE_RECONSTRUCTION,
SYMBOLIC_VISUALIZATION, ARTISTIC_PORTRAIT, INVESTIGATIVE_GRAPHIC, MAP_OR_TIMELINE, DOCUMENT_VISUALIZATION. Localised on-screen labels where a
generated visual could be mistaken for authentic evidence (AI Reconstruction, Illustrative Reconstruction, Artistic Illustration, Archival
Photograph, Authentic Footage). Never label generated documents/evidence/photos/recordings as authentic. Keep and integrate the existing
YouTube transparency / synthetic-content disclosure.

## Copyright
Before using external material establish rights; keep metadata: source URL, owner, licence, commercial rights, modification rights,
attribution, verification status. If authentic material is not legally usable: original graphics, independent environmental reconstructions,
illustrative visuals, original symbolic imagery, properly licensed alternatives. Never use AI to disguise/circumvent copyright; cropping,
recolouring, animating, tracing, stylising does not make a copyrighted image reusable.

## Languages
Nine languages, different brands. Reuse original visual assets across languages; do not regenerate identical cinematic images per language.
Localise: on-screen text, document explanations, board labels, timelines, captions, reconstruction notices, titles, subtitles. Keep each
channel's logo/branding; same verified facts in all languages.

## Reuse in documentary and Shorts
Authentic photos/key visuals may repeat when it serves a purpose; do not generate just to avoid legitimate reuse. Detect/avoid excessive
consecutive repetition, long irrelevant stretches, repeated generic environments without purpose, mechanical identical sequences. Keep
two Shorts per documentary (since 2026-12-09); reuse suitable originals in Shorts, matching each Short's own content.

## Planning metadata (extend existing visual plan; reuse existing fields)
segment id, scene id, speaker id, narrative purpose, selected category, visual description, selection rationale, authentic availability,
source references, verified details, unknown details, copyright status, reconstruction status, required disclosure, existing reusable asset,
generation requirements, animation requirements, continuity requirements, estimated generation cost.

## Visual inspector (extend the existing one, actionable corrections via existing QC loop)
Detect: irrelevant images, unsupported factual representation, invented identifiable faces, misleading reconstructions, inconsistent
recurring environments, historical inaccuracies, character inconsistencies, excessive repetition, needless image changes, graphic/exploitative
imagery, copyright concerns, missing disclosures, artificial compositions, over-reliance on generic AI imagery, needless generation costs.

## Cost
Maximise visual storytelling quality per cost, not image count. Before generating: existing original asset? authentic usable material? keep
current visual? present an existing visual differently? board/graphic better? still + controlled animation enough? does a new image
materially improve the film? is AI video really necessary? No mandatory percentages; distribution depends on the case.

## Pilot (before any expensive full render)
A representative ~5-minute section of an existing documentary (case 448 English): a visual plan showing, where appropriate, authentic photos,
AI environmental reconstruction, illustrative reconstruction, detective board, portrait animation, symbolic imagery, continuity across
speakers, reconstruction disclosures, reuse of existing assets. Targets high: credibility, relevance, cinematic quality, factual reliability,
continuity, originality, copyright safety, transparency; minimal: repetition, needless generation; cost optimised.

## Final report must list
Components inspected and reused, files modified, decision logic, reconstruction capabilities, copyright verification changes, transparency
integration, inspector changes, multilingual reuse, pilot results, generation costs, remaining limitations, unverified functionality; clearly
separate implemented+tested from proposed/incomplete.

## Principle
AI fills visual gaps, not factual gaps. Authentic = credibility, graphics = explanation, reconstructions = context/immersion, symbolic =
atmosphere. Every visual justifies its presence: the right image at the right moment.
