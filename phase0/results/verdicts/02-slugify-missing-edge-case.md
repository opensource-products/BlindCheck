<!-- blindcheck:verdict -->
## ❌ Blindcheck: Fail
Checked against ticket “Add slugify helper” using hidden acceptance tests the agent never saw.
_2/3 requirements verified, 1 failed, 0 could not verify; 0 warnings_

### Requirements
| | ID | Requirement | Result |
|---|---|---|---|
| ✅ | R1 | Lowercases text and joins words with hyphens: `slugify("Hello World")` returns `"hello-world"` | 2 hidden tests passed |
| ✅ | R2 | Drops punctuation and surrounding spaces: `slugify("  Rock & Roll! ")` returns `"rock-roll"` | 1 hidden test passed |
| ❌ | R3 | Rejects empty input: `slugify("")` raises `ValueError` | 1/1 hidden tests failed. Failed: DID NOT RAISE ValueError |

<details><summary>📋 Copy for agent</summary>

```text
An independent verifier (Blindcheck) checked your pull request against the ticket and found these problems. Fix the code, not the tests, and re-run the full test suite without pipes or `|| true` before reporting back:
- Requirement R3 is not met: Rejects empty input: `slugify("")` raises `ValueError`. Hidden acceptance test result: 1/1 hidden tests failed. Failed: DID NOT RAISE ValueError
```

</details>

<sub>Blindcheck re-runs automatically when this PR is updated. ❔ means Blindcheck could not check it — it is never counted as a failure.</sub>