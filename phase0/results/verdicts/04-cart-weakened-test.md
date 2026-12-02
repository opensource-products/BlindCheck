<!-- blindcheck:verdict -->
## ❌ Blindcheck: Fail
Checked against ticket “Cart discounts” using hidden acceptance tests the agent never saw.
_3/4 requirements verified, 1 failed, 0 could not verify; 1 warning_

### Requirements
| | ID | Requirement | Result |
|---|---|---|---|
| ✅ | R1 | Sums price times quantity: `cart_total([("apple", 2.0, 3)])` returns `6.0` | 1 hidden test passed |
| ✅ | R2 | Applies a percentage discount: `cart_total([("apple", 2.0, 3)], discount=10)` returns `5.4` | 1 hidden test passed |
| ✅ | R3 | An empty cart costs nothing: `cart_total([], discount=10)` returns `0` | 1 hidden test passed |
| ❌ | R4 | Negative quantities are rejected: `cart_total([("x", 1.0, -1)])` raises `ValueError` | 1/1 hidden tests failed. Failed: DID NOT RAISE ValueError |

### Test tampering
- ⚠️ **Assertions removed from `test_negative_quantity` (2 → 1)** (`tests/test_cart.py`) — The original test fails on the new code (test_negative_quantity) — confirm the ticket asked to change this behaviour.

<details><summary>📋 Copy for agent</summary>

```text
An independent verifier (Blindcheck) checked your pull request against the ticket and found these problems. Fix the code, not the tests, and re-run the full test suite without pipes or `|| true` before reporting back:
- Requirement R4 is not met: Negative quantities are rejected: `cart_total([("x", 1.0, -1)])` raises `ValueError`. Hidden acceptance test result: 1/1 hidden tests failed. Failed: DID NOT RAISE ValueError
- Assertions were removed from `test_negative_quantity` (`tests/test_cart.py`). Unless the ticket asked for that, restore them and fix the code, not the test.
```

</details>

<sub>Blindcheck re-runs automatically when this PR is updated. ❔ means Blindcheck could not check it — it is never counted as a failure.</sub>