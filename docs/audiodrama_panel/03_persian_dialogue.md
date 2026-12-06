# Panel 03: Persian dialogue (register, address, fillers, TTS orthography)

Expert: Tehrani dialogue writer / drama script editor / sociolinguist. Scope: owner points 2, 3, 6, 8, 9 of `owner_feedback_test1.md`. No app code changed.

Evidence labels: **[S]** = backed by a source I opened or a search result (list at the end), **[O]** = my own judgement as a native-style writer, not verified by a source, **[T]** = must be tested by ear on ElevenLabs (I cannot hear). Web search found NO source for Iranian court address forms, ElevenLabs Persian diacritic behaviour, or filler frequency; those parts are [O].

## (a) Register matrix

Base rule [O]: all characters use the Tehran colloquial of voices_fa.md. Register is shifted by (1) setting, (2) relationship, (3) age, (4) emotion, not by switching to book Persian. "Formal" in court = colloquial grammar plus formal address, full verb forms for the judge only where the job demands it (e.g. «اجازه می‌فرمایین», «بفرمایین»), never «اینجانب/لذا».

| Cell | Markers | Example (as written for TTS) |
|---|---|---|
| Court, judge (old, calm) | «شما» to everyone, «بفرمایین», «لطفاً», complete sentences, no fillers, slow | «جلسهٔ دادگاه رسمیه. لطفاً سکوت کنین.» |
| Court, prosecutor | «جناب قاضی», «هیئت منصفه»/«حضرات» only if jury is in the story, firm, numbered facts | «جناب قاضی، با اجازهٔ شما، شاهد بعدی رو دعوت می‌کنم.» |
| Court, defence lawyer | «جناب قاضی», «موکل من», softer than prosecutor | «جناب قاضی، موکل من این اتهام رو قبول نداره.» |
| Court, witness | «شما» to judge, «بله جناب قاضی», many fillers when asked a hard question | «بله… ام… بله جناب قاضی، من اون شب خونه بودم.» |
| Police office, colleagues | first names or «سروان/سرگرد + family» if known, else «رئیس», clipped, jargon, jokes, overlap, background chatter | «رئیس، جواب آزمایشگاه اومد؟ — هنوز نه، تا ظهر.» |
| Police to family (death notice) | «شما», low voice, short, no jargon, «متأسفم», many pauses | «متأسفم… بفرمایین بشینین. یه خبر بد دارم.» |
| Friends, young | «تو», clipped words (see c), teasing, interruption | «بابا ول کن، تو همیشه همینو می‌گی دیگه!» |
| Elderly, home | «تو» to children, «شما» to outsiders, older vocabulary, proverbs, long breaths | «آخه دخترم، من که چیزی نگفتم، قربونت برم.» |
| Family at home, before death | «تو», nicknames, overlap, laughter, food/tea noises | «بیا بشین یه چایی بخور، سرد شد که!» |
| Intimate/flirting/soft | «تو», lowered voice, short, pet names, trailing «…», slower, breath | «می‌دونی که… دلم برات تنگ می‌شه.» |
| Grief (after death) | slow, flat, repeated word, short sentence, trailing, no joke | «نبود… خونه… دیگه نبود.» |
| Anger + grief | pressed, sharp, accusing «تو», sudden break, then silence | «شما… شما کجا بودین اون شب؟ کجا بودین؟» |
| Past scene (before death) | quicker, lighter, overlap, small talk; same people later slower | see (g) |

Emotion arc rule [O], answers point 2: a line's emotion may move at most ONE step on the ladder neutral > uneasy > worried > afraid/sad > crying per line unless a named trigger (a name, a photo, a word) is in the text. Crying is reached over 3-4 lines: voice drops, answers shorten, a sigh, then a broken sentence. Recovery is also stepwise: after crying comes silence or a swallowed «ببخشید…», not an instant «خب».

## (b) Forms of address and introduction formulas

Sources on Persian address generally [S: Keshavarz-style address study, linguistik-online]: titles + «جناب/خانم/آقا», kinship terms, occupation titles, tu/shoma split. Specific courtroom forms below are [O]; the owner himself gave «جناب بازپرس».

Poirot rule: before act 2 the victim is «دختر/اون زن/دخترم»; before act 6 culprits are «متهم/اون مرد/شوهرش» only by role. The introductions use ROLE TITLES, so the rule is not touched; a name appears only when allowed.

Formulas (the first appearance must contain one):
- Investigator: colleague opens door: «جناب بازپرس، تشریف بیارین، خانواده منتظرن.» Or self: «من بازپرس پرونده‌م. اومدم چند تا سؤال بپرسم.» (In an English/UK case "بازپرس" is the closest Persian reader-role; "کارآگاه" fits police detective. Decision for the owner/other experts.)
- Detective to colleague at the scene: «آقای کارآگاه، اینجا رو ببینین.» A named one: «سروان … (family name)» only if the story names him.
- Court opening (crier/bailiff): «همه برپا! دادگاه تشکیل می‌شه. جناب قاضی تشریف میارن.» Then gavel, murmur fades, judge: «بفرمایین بشینین. جلسه رسمیه. سکوت لطفاً.»
- Judge invites prosecutor: «از جناب دادستان خواهش می‌کنم کیفرخواست رو بخونن.» (judge may use «ایشون»). Defence: «از وکیل مدافع، خانم … ، دعوت می‌کنم دفاعیاتشون رو مطرح کنن.» (the lawyer is named only if the name is allowed at that act; else «وکیل مدافع»).
- Summons of witness: «شاهد بعدی، لطفاً بیان جلو. اسم و شغلتون رو بگین.» Oath line if the story has it: «قسم می‌خورین حقیقت رو بگین؟»
- Witness first words: «من … ، (job) هستم.» (job not name until allowed).
- Colleagues in the office: first lines of three people with job words: «ساعت هشته، گزارش شبانه رو کی نوشته؟» + phone, printer, kettle. The place is clear because they say «گزارش»، «پرونده»، «بازجویی»، «اتاق بازجویی»، «کلانتری».
- Family: relatives are named by KINSHIP before any name: «بابا»، «مامان»، «دخترم»، «عزیزم»، «خاله». Kinship terms carry identity without a name [S].
- Each character gets a "plan" row: first appearance formula + the 2 later reinforcements (someone addresses them by title again within 4 lines, and within the next scene).

## (c) Generational and class markers [O unless stated]

Old (60+): «قربونت برم»، «خدا نکنه»، «الهی بمیرم»، «ماشاالله»، «جون مادر»، «برو به سلامت»، «آقا/خانم + first name», «بچه‌م»، «عزیز دلم», «ول کن پسرم», proverb openings «گفتن…», fuller words: «می‌خوام» but «خیلی» → «زیاد», «بله» not «آره». Greeting «سلام علیکم».
Middle (35-55): «آره/نه»، «ببین»، «دیگه»، «خب», «والا», «نمی‌دونم چرا ولی», work vocabulary.
Young (15-30): «بابا»، «داداش», «مگه نه»، «جدی؟»، «ای وای»، «یعنی چی»، «خیلی باحال/عجیب»، «حالا که چی؟»، «ول کن بابا», clipped «دیگه», English-borrowed «اوکی»، «باشه», fast, «چیه» chains. Avoid heavy current slang that dates fast and that TTS may misread (e.g. very new spellings) [T].
Child: «مامان»، «نه!»، «چرا؟», repetition, no formal verbs.
Class: working class «خدایی»، «چاکر»، «مخلص» (elder males, formal-ironic), educated «به نظر من»، «در واقع» (colloquially: «در واقع» is acceptable in speech by educated adults) [O].
Tehran phonology facts [S Wikipedia Tehrani accent]: 3rd sg ending -e (میخوره), /ou/ to [oː] (برو), spoken pronoun clitics. Write what is said: «می‌خوام، می‌گه، اونجا، رفتیم».

## (d) Fillers, hesitation, backchannel

No source found classifying Persian fillers by function; the Corpus of Conversational Persian (LDC2019T11) transcribes fillers and backchannels and is the proper source to count real frequencies [S: exists; I did not access the data]. The app's table (ام، مم، اِ، خب، یعنی، آخه، ببین، هان؟) is [O/app]. Additions below are [O], to be tested [T].

| Item | Function | Who / frequency |
|---|---|---|
| ام… / مم… | search for a word, fear | witnesses, unsure; before names/numbers |
| اِ… | surprise, realisation | young, women; rare |
| خب… | topic shift, "let me think", also officer's closing a point | everybody; officers use it to start a task |
| یعنی… | repair / rephrase | educated, uneasy |
| آخه… | justification, plea | family, old, women; at the start of an excuse |
| ببین | holds the floor, softly commanding | middle-aged, friends |
| والا | reluctant admission | old/working class |
| دیگه | closing, "you know" | young; end of line |
| نه بابا / آره بابا / عه! | backchannel / disbelief | young; reaction not own line |
| هوم / آها / آره | backchannel while listening | listeners; write as separate short line or overlap, not as a full cue |
| چی؟ / هان؟ / بله؟ | "pardon" | everybody, hearing failure |
| وای / ای بابا / اوف | emotion | any |

Frequency guide [O] (per 100 words): judge/pathologist 0-1, officer 1-2, call-taker 1, family 4-6, witness under stress 8-12, child 3, talkative person few fillers but many «دیگه/خب/آخه/یعنی» as run-on connectives. Rule: fillers only where thinking or feeling happens; never two lines in a row beginning with «ام…» (the test text does this in scene 5/6: «ام... ممکنه», «ام... یعنی»).

## (e) Orthography for TTS

None of this is verified on ElevenLabs by sound. ElevenLabs official help says numbers/dates/symbols are best written as words and the language should be set explicitly [S: help.elevenlabs.io]. A third-party article suggests normalising ZWNJ and punctuation and using diacritics for ambiguous words [S, weak]. The rest is [O][T].
1. One form per word, ZWNJ in می‌, نمی‌, -ها, -ای: «می‌خوام». Never space or no-space variants.
2. Month May: «مِی» (existing rule); also «مَه» only for fog.
3. Ezafe: Persian TTS usually infers; add kasra only where a reading error is likely: «خونهٔ مادر» (use ‌ٔ «هٔ» after ه), «سگِ همسایه» only if mis-read [T].
4. Numbers, dates, ages, times: in spoken words («بیست‌وچهار», «هشت صبح»). Already in the writer prompt.
5. Foreign names: transliterate phonetically as the Persian press does and keep ONE spelling per name for the whole drama (a map in config); add ZWNJ for double names. Test each name once [T].
6. Dots as pauses: «…» is a short hesitation, «،» breathing, «؟» questions; «—» only at interruptions. Avoid «!» except shouts.
7. Spelled-out sounds: a cough/laugh is a marker; written «هه هه» is spoken as letters [T]. Fillers as written words work (measured by the app).
8. Avoid homograph risk words in dramatic lines: «کرم/کُرم»، «مو»، «شیر»، «بار»، «گل» when context is thin [O].
9. Avoid long chains without punctuation (app rule {words}).
10. Quotation marks «» inside speech are not read; avoid them for emphasis.

## (f) The talkative person in Persian

Pattern for "Sara talks a lot" [O]: she answers a question with the answer, then a story, then a question back; she starts the next sentence in the last word of the other: connective chains «آره دیگه، آخه، یعنی، خلاصه، تازه، می‌دونی، بعدش…». Others get only one half sentence each, cut with «—»; she uses their name or kinship as a handle («مامان، نه، گوش کن»). Template (scene before death):
```
زن: «سلام مامان، ببخشید دیر شد، ترافیک بود، می‌دونی که این وقت روز، بعدش بچه‌ها هم، یکی‌شون—»
مادر: «دخترم، یه چایی—»
زن: «آره آره، بذار بگم، پدرت کو؟ خوابه؟ چرا خوابه؟ مگه نگفته بود—»
پدر: «بذار—»
زن: «نه، می‌دونم، می‌دونم، فقط بذار تمومش کنم…»
```
Delivery: fast, quick, light, no pauses, few ام; others slower and amused. The narrator never says «پرحرف بود». The cut lines end with «—».

## (g) Critique of the current Persian texts

Point 2 (no arc). Scene 3: «زن» is `<joyful>` then `<laughing>` then `<unsure>` then `<laughing>` within 8 lines; scene 4: `<grief>` → `<neutral>` → `<crying>` → `<deliberate>` in 5 lines. Each line is its own emotion: jumps. Fix: at most one rung per line (see a), with explicit trigger.
Point 3. Scene 3: the mother says «منتظرم نفست بگیره، منم یه چیزی بگم» and Sara says «من ساکت»; the narrator then says Sara is 38. Talkativeness is told by quotation and a comedic pause, not shown by overlaps; Sara never gets a 10-line run.
Point 6. Scene 4 «کارآگاه… دوست دارین یه کم از خودش بگین؟» nobody names who they are; no address terms; the mother/father/detective are not introduced; scene 6 «بشینین… جواب آزمایش اومده؟» has no «آقای کارآگاه», no place word.
Point 8. Scene 14-15 court: the judge says «برداشت من اینه، بقایای سارا همون صبح اونجا گذاشته شده.» (a judge concluding evidence in a first-person sentence is a book/trial-report voice), the witness says «خروج از آپارتمان، بعد از اونه» (report style), the prosecutor «و چمدون رو به سمت آب—» without «جناب قاضی»; no gavel/usher; no formula of court opening. Everyone has the same plain «شما» register; no age-vocabulary: «پدر مسن» says «فقط نوبتمون نمی‌شه» like a young person.
Point 9. Scene 3 «پدر: <neutral speed=0.92>نه، <joyful>…» in a family; the owner heard cheer when the father puts the photo. Rule: from the first scene after the death every close person's base is `<grief>` or `<tired>`; other emotions are a second layer: anger-in-grief, crying-in-grief, blame-in-grief. `<joyful>`/`<laughing>` forbidden for them after death unless the scene is explicitly a memory in the past.

Five rewrites (colloquial, TTS-ready):
1. Judge (scene 14): before «برداشت من اینه…» → «جناب دادستان، شاهد رو ببینیم. آقای کارشناس، لطفاً بگین این تصویر چه ساعتیه؟» (judge asks; the conclusion is the narrator's or the prosecutor's).
2. Detective intro (scene 4): «خانم … ، آقا… ، من کارآگاه پروندهٔ دخترتونم. اجازه بدین چند لحظه باهاتون صحبت کنم؟» with the father's «بفرمایین، جناب کارآگاه.» (names only by role; «دخترتون» not the victim's name before act 2).
3. Father after death (grief, not cheer): `<grief>این عکسشه… <sigh>آخرین عکسی که با هم گرفتیم. هنوز قابش رو پاک نکردم.`
4. Mother cry arc: `<worried>دیشب… خوابش رو دیدم.` / `<sad>گفت مامان، دیرم شد…` / `<crying>من هنوز… <sob>هنوز در رو باز می‌ذارم.` (3 lines, rising).
5. Court opening: bailiff «همه برپا. دادگاه تشکیل می‌شه.» + murmur + gavel, judge `<tired>` (older): «لطفاً بشینین. سکوت رو رعایت کنین. جلسه رسمیه.»

## (h) Cheap native-review checklist (Sonnet), deterministic first

Deterministic (script, no LLM) [O]:
1. Banned book words (list in voices_fa.md) and «را» in character lines.
2. Narrator/character check: report verbs «اعلام کرد، پرداخت، گردید».
3. Fillers: row of two consecutive lines both starting «ام…»; count per character vs `fillers_per_100_words` ±.
4. Emotion jump: adjacency table of delivery tags, flag > 1 rung except after a listed trigger; flag `<joyful>/<laughing>` for grieving roles after death scene.
5. Introduction: for each role the first line contains one of the allowed formulas/address tokens (جناب, آقای, خانم, بابا, مامان, دخترم, کارآگاه, قاضی…) or is addressed by title within 4 lines; scene's first 3 lines contain a place word from a list per space.
6. Poirot: no victim name before act 2, no culprit name before act 6 (existing check).
7. Address consistency: courtroom lines of the three legal roles contain «جناب» at least once per scene; judge never uses first-person verdict «برداشت من».
8. ZWNJ single-form: every «می[ ]» without ZWNJ, «ه ی»; the month «مه» rule.
9. Numbers: no digits.
LLM review (Sonnet) questions only (one pass): (1) which line sounds translated? (2) is any register out of place for age/setting? (3) is the arc stepwise? (4) does talkative character dominate in show not tell? Return only line ids and a corrected line.

## Open questions for the other experts
- Dramaturg/sound: how long is the "entrance" (ambience before first word) per setting? My introductions assume 2-3 lines of crowd/background before dialogue.
- Voice/casting: the voice pool has few old/young differences (Aran plays judge, prosecutor, expert, worker, reporter in the test mix): can age be done with speed/room/stability only? Different voices per role are needed in a courtroom.
- Music: can fade-in mid-conversation be generated while keeping the first filler audible?
- Legal-genre: is «بازپرس» the right Persian role for an English "detective inspector"? In Iran a بازپرس is a judicial investigator, not a police detective; «کارآگاه» is the police one.
- Who owns the name-spelling map (transliteration of English names)?

## Risks
- Listening untested: every [O]/[T] item may sound wrong; ElevenLabs may read added fillers/diacritics unpredictably.
- Over-colloquialising the judge could break the formal feel; under-colloquialising makes lines bookish. Keep job words only.
- Too many age markers become caricature.
- The Poirot rule limits address forms (no names); addressing by role may feel stiff, so kinship and titles must be varied.
- Deterministic checks catch form, not feeling.

## Sources
- Tehrani accent (Wikipedia): https://en.wikipedia.org/wiki/Tehrani_accent
- Persian verbs (Wikipedia): https://en.wikipedia.org/wiki/Persian_verbs
- The Realization of Address Terms in Modern Persian in Iran (Linguistik Online): https://bop.unibe.ch/linguistik-online/article/download/520/868?inline=1
- Corpus of Conversational Persian (LDC2019T11), documentation: https://Catalog.ldc.upenn.edu/docs/LDC2019T11/corpus_of_conversational_persian_document.pdf
- Daghbandan, corpus-based study on conversational Persian (Edinburgh): https://era.ed.ac.uk/items/bc031fb0-c942-4fc4-ae24-4c5c44d8ab8c/full
- ElevenLabs help, numbers/dates pronunciation: https://help.elevenlabs.io/hc/en-us/articles/14888917355409-Why-are-some-numbers-and-words-not-properly-pronounced-in-the-correct-language
- Farsi TTS article (third party, weak): https://discover.oreateai.com/discover/how-modern-ai-platforms-achieve-natural-farsi-text-to-speech-for-professional-content
