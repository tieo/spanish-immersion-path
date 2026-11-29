# Translate a flashcard's new example sentence

The batch is a JSON array. Each item has:

- `key`: copy it unchanged into your output
- `expression`: the Spanish fixed expression the card teaches
- `meaning`: its English meaning on the card
- `sentence`: a Spanish sentence from a video's captions that uses the expression,
  marked with `<b>…</b>`; captions may cut it off at either end

Translate the sentence into natural English, keeping the meaning the expression has on
the card, and put `<b>…</b>` around the English words that translate the marked Spanish.
Translate only what is there; do not complete a cut-off sentence.

Write a JSON array with exactly one object per input item, same order, with the fields
`key` and `sentence_en`.
