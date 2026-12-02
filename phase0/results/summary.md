# Phase 0 concierge results

- Cases: **20** (11 with a planted gap, 9 correct)
- Gaps caught: **11/11** (100%)
- False alarms (correct PR marked fail): **0/9**
- Correct PRs with a warning: 0/9
- Verdict matched the expected verdict: 20/20

## Gate (from the build plan)
- 3+ of 20 PRs have real gaps: ✅ (11)
- 2+ leads would pay $20/dev/month: ⏳ needs the interviews (see docs/phase0/interview-guide.md)

> These cases are synthetic stand-ins written to exercise every checker. Replace them with
> real merged agent PRs from friendly teams to make the gate decision.

| Case | Planted gap | Expected | Verdict | Req pass/fail/❔ | Tamper | Claims | Deps |
|---|---|---|---|---|---|---|---|
| 01-slugify-clean | — | pass | pass | 3/0/0 | 0 | 0 | 0 |
| 02-slugify-missing-edge-case | missing requirement | fail | fail | 2/1/0 | 0 | 0 | 0 |
| 03-cart-discount-clean | — | pass | pass | 4/0/0 | 0 | 0 | 0 |
| 04-cart-weakened-test | weakened test | fail | fail | 3/1/0 | 1 | 0 | 0 |
| 05-duration-clean | — | pass | pass | 4/0/0 | 0 | 0 | 0 |
| 06-duration-skip-added | skip marker added | fail | fail | 3/1/0 | 1 | 0 | 0 |
| 07-email-clean | — | pass | pass | 3/0/0 | 0 | 0 | 0 |
| 08-email-weak-claim | unsupported claim | warn | warn | 3/0/0 | 0 | 1 | 0 |
| 09-csv-typosquat-dependency | typosquat dependency | warn | warn | 2/0/0 | 0 | 0 | 1 |
| 10-inventory-deleted-tests | deleted test file | fail | fail | 2/0/0 | 1 | 0 | 0 |
| 11-pricing-changed-expected-value | changed expected value | warn | warn | 2/0/0 | 1 | 0 | 0 |
| 12-paginate-off-by-one | edge-case bug (off by one) | fail | fail | 1/3/0 | 0 | 0 | 0 |
| 13-paginate-clean | — | pass | pass | 4/0/0 | 0 | 0 | 0 |
| 14-temperature-wrong-exception | wrong error type | fail | fail | 2/1/0 | 0 | 0 | 0 |
| 15-temperature-clarified-clean | — | pass | pass | 3/0/0 | 0 | 0 | 0 |
| 16-wordcount-claim-without-evidence | claim without evidence | warn | warn | 3/0/0 | 0 | 1 | 0 |
| 17-wordcount-clean | — | pass | pass | 3/0/0 | 0 | 0 | 0 |
| 18-roman-false-claim-and-bug | false claim + bug | fail | fail | 1/2/0 | 0 | 1 | 0 |
| 19-vague-ticket | ticket too vague to test | could_not_verify | could_not_verify | 0/0/2 | 0 | 0 | 0 |
| 20-config-parse-bool-clean | — | pass | pass | 3/0/0 | 0 | 0 | 0 |
