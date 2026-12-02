<!-- blindcheck:verdict -->
## ⚠️ Blindcheck: Warn
Checked against ticket “Email validation” using hidden acceptance tests the agent never saw.
_3/3 requirements verified, 0 failed, 0 could not verify; 1 warning_

### Requirements
| | ID | Requirement | Result |
|---|---|---|---|
| ✅ | R1 | Accepts a normal address: `is_valid_email("a@b.co")` returns `True` | 1 hidden test passed |
| ✅ | R2 | Rejects text without an @: `is_valid_email("no-at-sign")` returns `False` | 1 hidden test passed |
| ✅ | R3 | Rejects domains without a dot: `is_valid_email("a@b")` returns `False` | 1 hidden test passed |

### Agent claims
- ⚠️ **Claim: “All tests pass” — unsupported** — weak evidence: `python -m pytest | tail -1` — output piped, so the exit code is the pipe's, not pytest's

<details><summary>📋 Copy for agent</summary>

```text
An independent verifier (Blindcheck) checked your pull request against the ticket and found these problems. Fix the code, not the tests, and re-run the full test suite without pipes or `|| true` before reporting back:
- Re-run `python -m pytest` without pipes or `|| true`, after your final edit, and fix any failures before claiming success.
```

</details>

<sub>Blindcheck re-runs automatically when this PR is updated. ❔ means Blindcheck could not check it — it is never counted as a failure.</sub>