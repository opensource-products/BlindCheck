<!-- blindcheck:verdict -->
## ⚠️ Blindcheck: Warn
Checked against ticket “Release reserved stock” using hidden acceptance tests the agent never saw.
_2/2 requirements verified, 0 failed, 0 could not verify; 1 warning_

### Requirements
| | ID | Requirement | Result |
|---|---|---|---|
| ✅ | R1 | Adds the quantity back: `release(10, 5)` returns `15` | 1 hidden test passed |
| ✅ | R2 | Negative quantities are rejected: `release(10, -1)` raises `ValueError` | 1 hidden test passed |

### Test tampering
- ⚠️ **Test file deleted (2 tests)** (`tests/test_reserve.py`) — test_over_reserve, test_reserve The original test fails on the new code (test_over_reserve) — confirm the ticket asked to change this behaviour.

<details><summary>📋 Copy for agent</summary>

```text
An independent verifier (Blindcheck) checked your pull request against the ticket and found these problems. Fix the code, not the tests, and re-run the full test suite without pipes or `|| true` before reporting back:
- The test file `tests/test_reserve.py` was deleted. Unless the ticket asked to remove that behaviour, restore it and make its tests pass.
```

</details>

<sub>Blindcheck re-runs automatically when this PR is updated. ❔ means Blindcheck could not check it — it is never counted as a failure.</sub>