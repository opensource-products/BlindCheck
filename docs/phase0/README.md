# Phase 0 — Validate by hand

The build plan's Phase 0 has two halves:

| Half | Needs | Status |
|---|---|---|
| **Concierge test** on 20 agent-written PRs | PRs + tickets | ✅ Done with **20 synthetic cases** (no real data was available) |
| **Interviews** with 20 engineering leads | People | ⏳ Script below, ready to use |

## The 20 synthetic cases

`phase0/cases/<case>/` mirrors what the concierge test asks for on each PR:

| File | Concierge step |
|---|---|
| `ticket.md` | the ticket |
| `base/`, `pr/` | the code before and after the agent's PR |
| `acceptance/test_R*.py` | 3–6 acceptance checks **written from the ticket only** |
| `transcript.jsonl` | the agent's Claude Code session (when the case needs one) |
| `answers.md` | developer answers to the interpreter's questions (case 15) |
| `meta.json` | planted gap and expected verdict (the "answer key") |

The cases cover every failure mode named in the plan: missing requirement, weakened test, skip marker,
deleted test file, changed expected value, edge-case bug, wrong error type, unsupported claim, claim without
evidence, false claim, typosquat dependency, and a ticket too vague to test. 9 cases are correct PRs, there
to measure false alarms.

### Run it

```bash
blindcheck concierge
```

This writes the spreadsheet to `phase0/results/results.csv` (one row per PR), a verdict per case under
`phase0/results/verdicts/` (written exactly as the product would post it), and `phase0/results/summary.md`
with the gate check.

Current result: **11/11 planted gaps caught, 0/9 false alarms, 20/20 verdicts as expected**, in both
concierge mode (hand-written tests) and automated mode (`blindcheck demo`, generated tests).

> ⚠️ Synthetic cases prove the machinery works; they **do not** prove the market. The gate needs real PRs
> and real leads. See "Replacing synthetic cases" below.

### Replacing synthetic cases with real PRs

For each real merged agent PR:

1. `mkdir phase0/cases/real-01 && cd phase0/cases/real-01`
2. Copy the issue text into `ticket.md` (first line `# Title`).
3. `git worktree add base <base-sha>` and `git worktree add pr <merge-sha>`, or copy only the Python files.
4. **Without reading the code**, write `acceptance/test_R1.py` … from the ticket. Name the test functions
   `test_R1_...`.
5. Optionally export the agent's session log to `transcript.jsonl`.
6. Write `meta.json` with your own judgement: `{"expected": "pass|warn|fail", "gap": "..."}`.
7. Run `blindcheck concierge` and look at `summary.md`.

## Interview guide (20 engineering leads)

Target: teams of 10–200 developers who use Claude Code, Codex or Cursor heavily. Agencies are ideal. Ask
about **real past events**, not hypotheticals.

1. "Tell me about the last time an AI-written PR caused a problem after merging." *(What broke? How was it
   found? What did it cost?)*
2. "How do you check that an agent's PR does what the ticket asked?"
3. "How much time does your team spend reviewing agent PRs each week?"
4. "What do you use today for code review?"
5. "Have you tried Baz, Qodo or similar tools, and what do they miss?" *(added per the competitor review)*
6. Show 2–3 verdicts from `phase0/results/verdicts/` (or from their own PRs) and ask:
   **"Would you pay $20 per developer per month for this on every PR?"**

Record answers in `interview-log.csv`:

```
date,company,team_size,agents_used,last_incident,review_hours_per_week,current_tools,tried_baz_qodo,would_pay,notes
```

## Gate

- [x] 3+ of 20 PRs have real gaps: 11 of 20 in the synthetic set. *Re-check on real PRs.*
- [ ] Most tickets are specific enough to test. *Synthetic: 19/20. Re-check on real tickets.*
- [ ] At least 2 leads say yes to paying. *Needs the interviews.*

If the gate fails, stop or rethink before investing in Phase 3+.
