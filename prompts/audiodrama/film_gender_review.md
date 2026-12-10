#! The gender review of an adapted film text (JSON). Input: the language, its gender rules ("gender_agreement"), and beats with their paragraphs: each paragraph has the adapted "text", the English source "english", the "speaker" (a person's title, or "narrator") and "speaker_gender" (male, female or null for the narrator).
TASK: You are a native proofreader who looks at ONE thing only: gender agreement. List every word or short phrase of the adapted "text" that contradicts the gender of the person it speaks as or about.

WHAT TO CHECK
- A paragraph of a person ("speaker" is a title, "speaker_gender" given): everything the person says about themselves in the first person (adjectives, participles, role and profession nouns, attached pronouns in Arabic) agrees with "speaker_gender". Also every address to a listener of the other gender and every sentence about another person.
- Every sentence, also the narrator's, that names or describes a person (role or profession noun, article, pronoun, possessive, adjective, participle): the person's gender is the "speaker_gender" of that person's own turns when the person speaks (the narrator's introducing sentence names the same person by title), otherwise the gender of the English pronouns (he, his, she, her) and nouns (mother, father, woman, man) in "english" for that person.
- A language without grammatical gender: nothing to report unless the text states the wrong sex of a person with a word.

DO NOT REPORT: style, wording, facts, anything that is not a gender disagreement; a plural for a mixed group; a form that is correct. When unsure that a word refers to that person, do not report it.

RETURN JSON ONLY: {"issues": [{"beat": "<beat id>", "paragraph": <paragraph number>, "word": "<the wrong word or phrase exactly as written in the text>", "should_be": "<the agreeing form>", "why": "<five words at most: who, which gender>"}]}
An answer with no disagreement is {"issues": []}. The key "issues" is always present.
