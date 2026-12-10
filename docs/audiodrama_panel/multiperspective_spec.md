# Dynamic Multi-Perspective First-Person Storytelling with a Central Narrator (owner spec, 2026-12-07)

Owner words, condensed without dropping a requirement. The owner pasted this as the new concept for how the STORY is told.
Keep ALL existing text-writing abilities and natural-speech techniques of the app (research, verification, writer/inspector agents,
Christie suspense, narrative quality, character development, voice casting, emotion, natural speech, breathing/pauses/hesitation,
pronunciation, multilingual, ElevenLabs, sound design, music, QC, owner lessons register, native layers, critic). Only the way the
story is distributed between narrator and characters changes. Keep the existing production mode so the new format can be compared.

## Target format
Not a single-narrator documentary and not a conventional audio drama. Characters are temporary FIRST-PERSON NARRATORS of events they
personally experienced; they do not necessarily talk to each other. Perspectives are woven into ONE continuous story. A CENTRAL NARRATOR
stays the backbone from start to end (never a mere announcer): time/place, introducing characters, context, relationships, chronology,
suspense, controlling information release, clarifying, summarising minor events, guiding between perspectives, continuity. He hands over
narration to a character only when that personal perspective has more dramatic, emotional or investigative value.
Must be understandable with eyes closed (audio-first).

## Avoid
Long reconstructed conversations; needless Q&A; characters describing ordinary activity with no value; artificial dialogue only to
introduce a voice; repetition; long monologues; forced performance; predictable narrator-character-narrator pattern; needless scene intros.

## Characters
Police, detectives, witnesses, neighbours, family, friends, forensic specialists, medical examiners, prosecutors, defence, judges,
journalists, dispatchers, suspects. Each says only what is supported by evidence and fits their involvement; no knowledge they could not
have had at that point; no invented memories, quotations, emotions or thoughts presented as fact.

## Dynamic interaction (most important)
Not whole-scene replacement, no long uninterrupted monologues. Moves between perspectives, motivated by the story: when a speaker
mentions another person/observation/event the story may jump to the person whose view adds most, then the first continues.
Examples: Narrator→Officer, Officer→Witness, Witness→Officer, Officer→Narrator, Narrator→Detective, Detective→Forensic, Forensic→Detective,
Detective→Narrator. Voices complement each other, do not alternate mechanically.
Fictional example: narrator: officers arrive, husband beside a neighbour / officer: neighbour was already there, husband distressed /
neighbour: I had known the family ten years, he came to my door / officer: our priority was whether anyone inside needed help /
narrator: the neighbour's account would later matter / neighbour: what I told investigators was what I saw / narrator: Detective Morgan
examined it with other evidence / detective: we needed to establish which parts could be confirmed. The app must generate such organic
transitions on its own, not copy this sequence.

## Selective use
Character voice only for: emotional significance, discoveries, personal experience, conflicting statements, investigative developments,
witness observations, forensic revelations, court developments, turning points, suspense, human consequences, authenticity.
Narrator alone for: routine, background, chronology, administrative detail, repetition, minor developments, no reliable first-person
material, anything shorter by narration. A change of speaker is not automatically better; every voice must justify itself.

## Speaker identification without visuals
Introduce important characters naturally at first appearance (narrator: "Detective Morgan coordinated the investigation" → Morgan speaks;
or self-identification by context: "As the medical examiner my job was..."). No name announcement before every sentence. Reintroduce when
returning after long absence, similar characters, possible confusion, role change. Recognition through consistent voice identity.
Poirot rule of the app stays (victim name from act 2, culprits from act 6).

## Cognitive load
Classify primary / recurring secondary / temporary supporting / narrator-only people. No separate voice for every mentioned person; a
minor person gets a voice only if the perspective materially improves the story. No fixed universal limit; number of active voices set
dynamically per case. Recurring characters keep their voice.

## Emotion and performance
Consider identity, profession, age, relation to victim/investigation, context, evidence-supported emotional circumstances, environment,
culture/language. Officer ≠ grieving relative; medical examiner ≠ theatrical storyteller; judge ≠ frightened witness. Family may be
emotional only where sources support it, proportionate and respectful. Keep breathing, pauses, rhythm, hesitation, variation, controlled
intensity, speed changes, character vocabulary, professional speech, emphasis. No exaggerated acting, artificial crying, unsupported emotion.

## Authentic vs reconstructed audio
Use real, legally usable recordings first (emergency calls, interviews, court recordings, public statements, press conferences). If only a
transcript exists: clearly identified performed reading. If only a summary exists: narrator or clearly distinguishable dramatised paraphrase.
Never fabricate an emergency call/testimony/conversation as authentic. Authentic vs synthetic distinguishable by disclosure and metadata.
Environment processing (phone, recorder, courtroom acoustics, interview room) must not hurt intelligibility or falsely imply authenticity.

## Court
Not a long theatrical trial conversation: narrator + documented court statements + relevant testimony + supported personal perspectives
(prosecutor, victim's sister, judge, each short, narrator bridging). Grounded in records.

## Suspense
Strong hook, controlled information release, narrative questions, open contradictions, real revelations, emotional progression, logical
investigation, satisfying resolution. No premature conclusions because a perspective is available. One shared plan for narrator and
characters. A new voice must add immersion, understanding, emotion or suspense. No padding.

## Audio-first opening
May open with an immersive audio opening (documented call, witness statement, recording, court statement), then narrator sets context. Not
the same type every time; chosen by narrative value.

## Immersion and transparency
No production commentary in the story ("we researched", "we reconstructed"). An introductory disclosure that it is based on a real case and
may contain reconstructed/performed material. Mark reconstructed recordings unobtrusively. Keep internal source references/provenance; keep the
distinction authentic evidence / performed quotation / documented paraphrase / narrative interpretation.

## Implementation
Reusable, application-wide, any case/length/language/cast/source material. Investigate the architecture first, reuse existing agents and
components, no new agent where an existing one can do it, no needless complexity. Functions: narrative structure planning, character
classification, perspective selection, dynamic transitions, continuity, recognizability, emotion, audio source classification, factual
attribution, suspense management, dialogue reduction, pacing, multilingual consistency, audio generation, quality evaluation.
Segment metadata (adapt to existing models): segment id, scene id, speaker id, character role, perspective, spoken text, emotional profile
and intensity, speaking style, audio source type, source references, transition rationale, narrative importance, environmental audio,
continuity, speaker-identification requirement, reconstruction status.

## Inspector (extend the existing one; actionable corrections via existing QC loop)
Detect: needless speaker changes, long monologues, artificial conversations, confusing identities, too many voices, repetition, slow
progress, unnatural transitions, unsupported knowledge, invented quotes, unsupported emotion, premature revelations, lost suspense,
chronology errors, inconsistent voices, over-theatricality, over/under-use of narrator, poor audio-only comprehension, misleading
reconstructed audio.

## Pilot (before any expensive full run)
~5 minutes from an existing case with: central narration, police/investigative perspective, witness or family perspective, natural
transitions, a returning character, emotional variation, a narrator-only section, an important revelation. Compare against single-narrator
and audio-drama formats. Targets high: engagement, suspense, natural speech, emotional authenticity, recognizability, audio-only
comprehension, factual reliability, momentum; minimal: repetition, unnecessary dialogue, theatricality, cognitive overload.

## Principle
Not more voices: the right person tells the right part at the right moment. Cinematic, emotionally engaging investigative audio
documentary, not audiobook, podcast conversation or theatrical drama.
