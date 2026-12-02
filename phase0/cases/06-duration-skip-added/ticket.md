# Parse durations

Add `timeutil.duration.parse_duration(text)` returning seconds.

## Acceptance criteria
- Hours and minutes: `parse_duration("1h30m")` returns `5400`
- Seconds only: `parse_duration("45s")` returns `45`
- Hours only: `parse_duration("2h")` returns `7200`
- Garbage is rejected: `parse_duration("abc")` raises `ValueError`
