# Temperature conversion

Add `units.temperature.to_celsius(fahrenheit)`.

## Acceptance criteria
- Boiling point: `to_celsius(212)` returns `100.0`
- Freezing point: `to_celsius(32)` returns `0.0`
- Temperatures below absolute zero are impossible: `to_celsius(-500)` raises `ValueError`
