# Add slugify helper

Add a `slugify` helper to `textkit.slug` so article titles can be used in URLs.

## Acceptance criteria
- Lowercases text and joins words with hyphens: `slugify("Hello World")` returns `"hello-world"`
- Drops punctuation and surrounding spaces: `slugify("  Rock & Roll! ")` returns `"rock-roll"`
- Rejects empty input: `slugify("")` raises `ValueError`
