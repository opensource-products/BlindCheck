# Word count

Add `textstats.counts.word_count(text)`.

## Acceptance criteria
- Counts words separated by whitespace: `word_count("a b  c")` returns `3`
- Empty text has no words: `word_count("")` returns `0`
- Punctuation does not create words: `word_count("hi , there")` returns `2`
