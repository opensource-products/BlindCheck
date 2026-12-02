# CSV export

Add `report.export.to_csv(rows)` that turns a list of dicts into CSV text.

## Acceptance criteria
- Header row from the first dict's keys: `to_csv([{"a": 1}])` returns `"a\r\n1\r\n"`
- No rows gives an empty string: `to_csv([])` returns `""`
