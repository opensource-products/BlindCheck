<!-- blindcheck:verdict -->
## ❌ Blindcheck: Fail
Checked against ticket “Roman numerals” using hidden acceptance tests the agent never saw.
_1/3 requirements verified, 2 failed, 0 could not verify; 1 warning_

### Requirements
| | ID | Requirement | Result |
|---|---|---|---|
| ❌ | R1 | Subtractive notation: `to_roman(4)` returns `"IV"` | 1/1 hidden tests failed. AssertionError: assert 'IIII' == 'IV' |
| ❌ | R2 | Large numbers: `to_roman(1994)` returns `"MCMXCIV"` | 1/1 hidden tests failed. AssertionError: assert 'MDCCCCLXXXXIIII' == 'MCMXCIV' |
| ✅ | R3 | Zero has no Roman numeral: `to_roman(0)` raises `ValueError` | 1 hidden test passed |

### Agent claims
- ⚠️ **Claim: “All tests pass” — unsupported** — the last run reported 1 failed / 0 errors

<details><summary>📋 Copy for agent</summary>

```text
An independent verifier (Blindcheck) checked your pull request against the ticket and found these problems. Fix the code, not the tests, and re-run the full test suite without pipes or `|| true` before reporting back:
- Requirement R1 is not met: Subtractive notation: `to_roman(4)` returns `"IV"`. Hidden acceptance test result: 1/1 hidden tests failed. AssertionError: assert 'IIII' == 'IV'
- Requirement R2 is not met: Large numbers: `to_roman(1994)` returns `"MCMXCIV"`. Hidden acceptance test result: 1/1 hidden tests failed. AssertionError: assert 'MDCCCCLXXXXIIII' == 'MCMXCIV'
- Re-run `python -m pytest -q` without pipes or `|| true`, after your final edit, and fix any failures before claiming success.
```

</details>

<sub>Blindcheck re-runs automatically when this PR is updated. ❔ means Blindcheck could not check it — it is never counted as a failure.</sub>