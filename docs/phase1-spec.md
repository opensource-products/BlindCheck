# Phase 1 — Design spec (MVP)

Status: **locked for the MVP** · Covers build-plan steps 5–9 · Implementation: Phase 2 (this repo)

## 1. Scope (Step 5)

**In scope**

| Area | MVP choice |
|---|---|
| Integration | GitHub App only |
| Language / tests | Python projects using pytest |
| Ticket source | GitHub Issues (opt-in with the `verify` label) |
| Agent | Claude Code (claim checking reads its JSONL session log) |
| Checks | 1. hidden acceptance tests · 2. test tampering · 3. claim checking · 4. dependency checking |

**Out of scope for now:** other languages, GitLab, Linear, Jira, dashboards, billing, SSO and other
enterprise features.

## 2. Architecture: seven parts (Step 6)

```
 GitHub ──webhooks──▶ (1) GitHub App ──▶ job queue ──▶ (2) Interpreter ──▶ issue comment ──/confirm──▶ locked requirements
                         │                                                                               │
                         │  PR opened/updated                                                            ▼
                         └──────────────▶ public interface (ast) ──▶ (3) Test generator ──▶ (4) Hidden test vault
                                                                                                  │ short-lived token
 customer CI ── Blindcheck Action ──▶ (5) Runner: hidden tests + clean re-run ◀─────────────────────┘
                                         │ results
                                         ▼
                      (6) Checkers: tamper · claims · dependencies ──▶ (7) Verdict engine ──▶ PR comment + check run
```

| # | Part | Module | Model |
|---|---|---|---|
| 1 | GitHub App: webhooks, comments, check runs | `blindcheck/app.py`, `blindcheck/github.py` | — |
| 2 | Interpreter: ticket → requirements + open questions | `blindcheck/interpreter.py`, `blindcheck/llm.py` | Claude Sonnet 5.5 |
| 3 | Test generator: requirements + interface → pytest | `blindcheck/interface.py`, `blindcheck/testgen.py` | Claude Opus 5.5 |
| 4 | Hidden test vault (encrypted) | `blindcheck/vault.py` | — |
| 5 | Runner (customer CI) | `blindcheck/runner.py`, `blindcheck/runner_client.py`, `action/action.yml` | — |
| 6 | Checkers | `blindcheck/checkers/{tamper,claims,deps}.py` | Haiku 5.5 for claim extraction only |
| 7 | Verdict engine | `blindcheck/verdict.py` | none (deterministic template) |

Orchestration lives in `blindcheck/pipeline.py`. `blindcheck/local.py` runs the same parts with no GitHub
or database (`blindcheck demo`).

## 3. The hardest problem: tests for code they have not seen (Step 7)

Two stages, so the requirements stay independent of the agent's code:

1. **At ticket time** — the interpreter turns the issue into atomic requirements (`R1`, `R2`, …), each with a
   `testable` flag and the ticket's own examples. Ambiguities become open questions. The developer answers
   them or replies `/confirm`; the requirements are then **locked** and become the contract.
2. **At PR time** — `ast` extracts only the public interface (signatures, class names, docstrings, HTTP routes;
   never function bodies or module constants). The test generator sees the locked requirements plus that
   interface and writes one test file per requirement, with test names starting `test_<ID>_` so results map back.

Generated tests run inside a throwaway copy of the project, so its pytest config and `conftest.py` apply.
A test that calls the interface with the wrong signature, or can't run in this environment (async without a
plugin, a Django settings error, missing fixtures), counts as **could not verify**.

Generated tests are validated before they're stored: valid Python, imports resolve to the project, the
standard library or declared dependencies, at least one assertion, no skip or xfail. Broken tests are
regenerated, with the problems fed back to the model, up to 3 times. A requirement that never gets a valid
test is reported as **could not verify**, never as a failure.

## 4. Where tests run (Step 8)

**Customer CI** (recommended in the plan, implemented). The Blindcheck GitHub Action:

1. proves which repository it runs for with a GitHub Actions **OIDC token** (or a static key for self-hosted
   runners);
2. gets a **short-lived (10 min) signed token** scoped to one verification;
3. downloads the hidden tests and the base versions of any tampered tests;
4. runs them in a temp directory outside the repo; Blindcheck itself is installed in an isolated virtualenv;
5. deletes them and posts JSON results back.

Blindcheck never stores or executes customer code on its servers. The backend reads a tarball of the PR in
memory only to extract the interface and diff the test and dependency files, then discards it.

## 5. Tech stack (Step 9)

| Part | Choice | Notes |
|---|---|---|
| Backend | Python 3.11+, FastAPI | `blindcheck serve` |
| GitHub | GitHub App, webhooks, Checks API | manifest in `app.yml` |
| Database | PostgreSQL (SQLAlchemy 2) | SQLite by default for local runs |
| Job queue | Redis + RQ | `BLINDCHECK_QUEUE=rq`; in-process background tasks locally |
| Vault | Fernet-encrypted blobs, pluggable store | local disk for the MVP; `S3BlobStore` (SSE-KMS) ready |
| AI | Claude via the official `anthropic` SDK, structured outputs | offline rule-based fallback when no API key |
| Hosting | One provider (Fly.io/AWS/GCP); `Dockerfile` and `docker-compose.yml` included | |

## 6. Verdict rules

| Situation | Requirement / finding | Effect on the check |
|---|---|---|
| All hidden tests for a requirement pass | ✅ pass | |
| Any hidden test for it fails | ❌ fail | **fail** |
| Test could not run (timeout, import, fixture or environment error), requirement not testable, no valid test | ❔ could not verify | warn (or could-not-verify if nothing was verified) |
| Test kept but neutralised (new `skip`/`xfail`, always-true assert) **and** that same original test fails on the new code (clean re-run of only the touched tests) | ❌ tamper confirmed | **fail** |
| Test deleted, renamed, shortened or re-valued, and the original fails | ⚠️ warn: "confirm the ticket asked to change this behaviour" (a ticket that changes behaviour makes old tests fail on purpose) | warn |
| Original test fails only because the API it used was removed (`AttributeError`, `ImportError`) | ⚠️ unconfirmed | warn |
| PR adds pytest hooks or collection changes (`pytest_runtest_*`, `hookwrapper`, `collect_ignore`, `-p` in addopts), `sitecustomize.py`/`.pth`, or edits a CI workflow | ⚠️ warn; hidden tests and the clean re-run use the **base** `conftest.py` files | warn |
| Test weakened, but the original still passes | ℹ️ info | none |
| Claim without evidence, piped/`|| true` evidence, failures in the log, edits after the last run | ⚠️ warn | warn |
| New direct dependency (lock files ignored): near-typo of a popular package, not on PyPI, new (<90 days) or rarely downloaded (<1k/month); at most 25 PyPI lookups, 60 s overall | ⚠️ warn | warn |
| The runner never reports (fork PR without OIDC, failed CI, lost job) | check closed by the sweeper after 45 min | could not verify |

GitHub check conclusions: pass → `success`, fail → `failure`, warn and could-not-verify → `neutral`.
Principle from the plan: **when unsure, "could not verify", never "fail"**.

## 7. Security notes

- Webhooks are verified with `X-Hub-Signature-256`. Without a secret the server refuses webhooks unless
  `BLINDCHECK_DEV=1`.
- Runner endpoints require an OIDC token whose `repository` claim matches the request (or, for self-hosted CI,
  a key from `BLINDCHECK_RUNNER_KEYS` scoped to repositories), then a short-lived HMAC token scoped to one
  verification. The global `BLINDCHECK_RUNNER_API_KEY` works only in dev mode.
- Docstrings from the code under test reach the model marked as untrusted. The prompt forbids taking expected
  values or skip decisions from them.
- Hidden tests are encrypted at rest and only exist in plain text inside the runner's temp directory.
- Paths from the API are confined to the checkout (no `../` writes).
- The Claude Code hook uses only the standard library and never blocks the agent. It authenticates with a
  separate upload-only key, so the agent's machine never holds a key that can read hidden tests.
- Only repository owners, members and collaborators can answer questions or `/confirm` requirements.
- Outside dev mode the server refuses to start with a default token secret, no vault key or no webhook secret.

**Known trust limits (MVP).** The hidden tests run in the PR's own CI job. Code in the PR (a `conftest.py`, a
pytest plugin, the code under test) runs in the same job and could in principle read the tests from the temp
directory or interfere with results. The OIDC token proves the repository, not that the workflow is
unmodified. Hardening options for later phases: verify the OIDC `job_workflow_ref` against a pinned reusable
workflow, restore base `conftest.py` and pytest config files for the clean re-run, or run tests on Blindcheck
infrastructure for customers who accept that. Failure messages from hidden tests are shown in the verdict and
the copy-for-agent block on purpose: they are the feedback the agent needs, and the tests are regenerated
only when the interface changes.

## 8. Phase 2 build checklist → code

| Step | What | Where |
|---|---|---|
| 10 | Repo, CI, PostgreSQL, job queue, error logging | `.github/workflows/ci.yml`, `db.py`, `jobs.py`, `logging_setup.py` (JSON logs + optional Sentry) |
| 11 | GitHub App, minimal permissions | `app.yml`, `github.py` |
| 12 | Webhooks: issue opened/edited/labeled, issue comment, PR opened/updated | `app.py::dispatch` |
| 13 | `verify` label → Claude → structured requirements JSON | `interpreter.py`, `llm.py::AnthropicLLM.interpret` |
| 14 | Requirements comment; `/confirm` or answers update it | `pipeline.handle_issue_comment` |
| 15 | Lock confirmed requirements | `Ticket.status = "locked"` |
| 16 | Public interface via `ast` | `interface.py` |
| 17 | Claude writes pytest tests tagged with requirement IDs | `llm.py::AnthropicLLM.generate_tests` |
| 18 | Validate tests, regenerate broken ones | `testgen.py` |
| 19 | Encrypt and store in the vault, linked to the PR | `vault.py`, `Verification.vault_key` |
| 20 | GitHub Action: fetch with short-lived token, run, delete, report | `action/action.yml`, `runner_client.py` |
| 21 | Timeouts, missing deps, DB-needing tests → could not verify | `runner.py` |
| 22 | Tamper detection + clean re-run | `checkers/tamper.py`, `runner.clean_rerun` |
| 23 | Claim checking from the session JSONL | `checkers/claims.py`, `hooks/upload_transcript.py` |
| 24 | Dependency checking via PyPI + typosquats | `checkers/deps.py` |
| 25 | One verdict comment + pass/warn/fail check | `verdict.py`, `pipeline.complete_verification` |
| 26 | "Copy for agent" block | `verdict.agent_block` |
| 27 | Re-run on PR update (tests reused while the interface is unchanged) | `pipeline.handle_pull_request` |

## 9. Known limits of the MVP (inputs for Phase 3)

- The offline rule-based interpreter and generator only understand tickets with concrete examples
  (`` `f(x)` returns `y` ``). With an API key, Claude handles free-form tickets.
- HTTP-route tests are possible through the interface (routes are extracted), but the generator prompt is
  tuned for function-level tests first.
- One verification per PR head SHA. Re-labelling a locked issue doesn't re-open it (by design: the contract is
  fixed).
- The local vault store is single-node; switch to S3 before running more than one API instance.
