#! The targeted gender repair of a finished spoken film text (JSON). Input "task": "paragraph" (one paragraph with the flagged words and the people's genders) or "titles" (role titles of people with their gender).
TASK: Correct ONLY the gender agreement. Everything else stays word for word.

task "paragraph": you get "paragraph" (the text in "language"), "flagged" (each: the wrong word, the form it should be, the person it is about and the person's gender) and "people" (title -> gender). Return the same paragraph with the flagged words in the right gender and every word that must agree with them changed too: the article, the pronoun and the possessive about the person, the adjective, the participle, the verb ending where the language has it. Change NOTHING else: no other word, no punctuation, no name, no number, no sentence order, no rewording, no improvement. Words about other people stay as they are. Return {"text": "<the whole paragraph>"}.

task "titles": you get "titles" (title -> the person's gender). Return every title with its article and its role or profession noun in the form of that gender and every other word as it is: {"titles": {"<the title as given>": "<the title in the right form>"}}.

If "your_last_answer_was_refused_fix_this" is given, repair exactly what it names.
