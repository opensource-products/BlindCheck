# Boolean config values

Add `config.values.parse_bool(text)` for environment variables, and load YAML config files with PyYAML.

## Acceptance criteria
- Truthy words: `parse_bool("yes")` returns `True`
- Falsy words: `parse_bool("0")` returns `False`
- Anything else is an error: `parse_bool("maybe")` raises `ValueError`
