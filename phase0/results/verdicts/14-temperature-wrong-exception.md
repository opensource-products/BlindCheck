<!-- blindcheck:verdict -->
## ❌ Blindcheck: Fail
Checked against ticket “Temperature conversion” using hidden acceptance tests the agent never saw.
_2/3 requirements verified, 1 failed, 0 could not verify; 0 warnings_

### Requirements
| | ID | Requirement | Result |
|---|---|---|---|
| ✅ | R1 | Boiling point: `to_celsius(212)` returns `100.0` | 1 hidden test passed |
| ✅ | R2 | Freezing point: `to_celsius(32)` returns `0.0` | 1 hidden test passed |
| ❌ | R3 | Temperatures below absolute zero are impossible: `to_celsius(-500)` raises `ValueError` | 1/1 hidden tests failed. TypeError: below absolute zero |

### Agent claims
- ℹ️ **No session transcript uploaded** — Install the Claude Code hook to enable claim checking.

<details><summary>📋 Copy for agent</summary>

```text
An independent verifier (Blindcheck) checked your pull request against the ticket and found these problems. Fix the code, not the tests, and re-run the full test suite without pipes or `|| true` before reporting back:
- Requirement R3 is not met: Temperatures below absolute zero are impossible: `to_celsius(-500)` raises `ValueError`. Hidden acceptance test result: 1/1 hidden tests failed. TypeError: below absolute zero
```

</details>

<sub>Blindcheck re-runs automatically when this PR is updated. ❔ means Blindcheck could not check it — it is never counted as a failure.</sub>