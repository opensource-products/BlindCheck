<!-- blindcheck:verdict -->
## ❌ Blindcheck: Fail
Checked against ticket “Pagination” using hidden acceptance tests the agent never saw.
_1/4 requirements verified, 3 failed, 0 could not verify; 0 warnings_

### Requirements
| | ID | Requirement | Result |
|---|---|---|---|
| ❌ | R1 | First page: `paginate(list(range(10)), page=1, size=3)` returns `[0, 1, 2]` | 1/1 hidden tests failed. assert [3, 4, 5] == [0, 1, 2] |
| ❌ | R2 | Last partial page: `paginate(list(range(10)), page=4, size=3)` returns `[9]` | 1/1 hidden tests failed. assert [] == [9] |
| ✅ | R3 | Empty input: `paginate([], page=1, size=3)` returns `[]` | 1 hidden test passed |
| ❌ | R4 | Page numbers start at 1: `paginate([1], page=0, size=3)` raises `ValueError` | 1/1 hidden tests failed. Failed: DID NOT RAISE ValueError |

<details><summary>📋 Copy for agent</summary>

```text
An independent verifier (Blindcheck) checked your pull request against the ticket and found these problems. Fix the code, not the tests, and re-run the full test suite without pipes or `|| true` before reporting back:
- Requirement R1 is not met: First page: `paginate(list(range(10)), page=1, size=3)` returns `[0, 1, 2]`. Hidden acceptance test result: 1/1 hidden tests failed. assert [3, 4, 5] == [0, 1, 2]
- Requirement R2 is not met: Last partial page: `paginate(list(range(10)), page=4, size=3)` returns `[9]`. Hidden acceptance test result: 1/1 hidden tests failed. assert [] == [9]
- Requirement R4 is not met: Page numbers start at 1: `paginate([1], page=0, size=3)` raises `ValueError`. Hidden acceptance test result: 1/1 hidden tests failed. Failed: DID NOT RAISE ValueError
```

</details>

<sub>Blindcheck re-runs automatically when this PR is updated. ❔ means Blindcheck could not check it — it is never counted as a failure.</sub>