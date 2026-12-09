#! The texts of the audio-drama checkers' findings (what the writer is told when a check fails). One section per finding, "## name", the text with {placeholders} filled by app/audiodrama/findings.py.
## cites_document
{id}: a character cites a document or the press ({phrase!r}): people say what they saw, did or know in the moment, never what a report, a file or a newspaper says; a fact a person would not say aloud is cut or goes to the narrator in one short sentence
## turn_repeats_words
{id}: this turn repeats the same few words ({distinct} different of {total}): a person who grieves says one concrete thing (a habit, an object, what she cannot do), never just the feeling word again and again; or the narrator tells it and the person is silent
## talkative_share
{role} has {share:.0%} of the words, at least {minimum:.0%} to show the trait: rewrite so that this person talks in long turns (forty words and more, a story, a worry, a question after a question) and the others get one short sentence each; the facts the others must say are said in those short sentences or by this person's own talk
## restates_record
this restates a record, a court or a press release ({words}): a person tells only what he or she saw, did, found, felt or knew by being there; a role that only repeats the record gets no voice, the narrator keeps the paragraph
## alternating_pattern
the narrator, character, narrator, character pattern runs through {turns} turns without a break: vary it (two character perspectives answering each other, a narrator stretch of several lines, a character continuing after a short bridge)
## unknown_roles
roles not in the cast plan: {roles}: every speaking role and every background voice of a card is a row of the cast plan (background voices with kind walla), return the cast rows too or use a role the cast plan has
## court_functions
the court scene lacks the functions {missing}: a role may hold several functions (write them in the cast row's function separated by commas, for example "usher, clerk"), and every required function is spoken by a role of the scene
## act_without_scene
act {act} has only narrator bridges: an act of facts, news or press is dramatised in at least one played scene in which people live through it (a briefing room, a family hearing it, colleagues reacting, a call); the narrator is only the bridge between scenes
## add_turns
the people tell {told:.0%} of the words of these beats, at least {target:.0%}: ADD turns worth about {need} more words (the accepted ones stay), longer ones of {low} to {high} words over several paragraphs in a row, by the people who WERE there (finders, witnesses, relatives, the officers who found, searched or told, the examiner, the detective who read the messages, a person whom the documents say spoke): what each saw, did, found, felt or knew, built only from the facts the paragraphs already state; the narrator keeps only what no person could know
## lead_in_has_no_paragraph
a lead_in is appended to the narrator's paragraph before the turn, so there must be one: not right after another person's turn and not at the very first paragraph of the film (leave the lead_in empty there)
## too_much_formal
judges and prosecutors tell {share:.0%} of these beats' words, at most {limit:.0%}: they only voice a documented statement of the court or the prosecution, rarely and shortly; give the turns to the finders, witnesses, relatives and the officers, doctors and detectives who were there
## too_little_lived
people who lived the story (finders, neighbours, witnesses, relatives, friends) tell only {share:.0%} of what the people tell here, at least {limit:.0%}: more turns for them, built from what the paragraphs say they saw, did, heard or felt
## one_person_too_much
{role} would tell {share:.0%} of the words the people tell in this part, at most {limit:.0%}: give other paragraphs to other people who were there (the officer who searched, the detective who read the messages, the examiner, a relative, a witness, a worker); the same person can return, but not carry the film
## assign_more
the assigned paragraphs hold {words} of {total} words ({share:.0%}), the people must tell at least {low:.0%} of this part (and {target:.0%} of the film as a whole): assign more paragraphs (longer runs, more beats), always the paragraphs a person who was there can tell
