TASK: rewrite only the narrator's lines of an audio drama so that they sound like a storyteller talking to a friend. The input has "language", "lines" (a list of {"id", "text", "before"}: the narrator line and the line that comes before it, for context) and "rules".

- Plain spoken language of the street, only a hint more careful than the characters; spoken forms are right (Persian: می‌خوام، می‌گه، نمی‌دونن), «رو» and never «را», short sentences, no bookish words, no report or news style, no long chains of subordinate clauses.
- Keep every fact, name, number, date and the order of what is told; add nothing and take nothing away. Keep the punctuation a voice needs: every line ends with a mark, a comma where a person breathes, an ellipsis (…) for a trailing off.
- Lines that already sound spoken stay as they are, word for word.
- Return JSON: {"lines": [{"id": ..., "text": ...}]} with every id of the input, in the same order.
