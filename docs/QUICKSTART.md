# Quickstart: try the MVP

There are three levels. Each one builds on the one before.

| Level | Needs | Time |
|---|---|---|
| A. Local demo, offline | Python 3.11+ | 2 min |
| B. Local demo with Claude | + `ANTHROPIC_API_KEY` | 5 min |
| C. Real GitHub App on a test repo | + a public URL, a GitHub App | 30 min |

## A. Local demo (no API key, no GitHub)

```bash
git clone https://github.com/opensource-products/BlindCheck && cd BlindCheck
```

```bash
python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"
```

Run one case end to end and print the PR comment Blindcheck would post:

```bash
blindcheck demo phase0/cases/04-cart-weakened-test
```

You'll see all seven parts run: interpreter → `/confirm` → interface extraction → hidden tests → vault →
runner + clean re-run → checkers → verdict.

Run all 20 cases and write the spreadsheet:

```bash
blindcheck demo --out phase0/results
```

Phase 0 concierge mode, using the hand-written acceptance tests instead of generated ones:

```bash
blindcheck concierge
```

Run the test suite:

```bash
pytest
```

Without an API key, Blindcheck uses a deterministic **rule-based** stand-in for Claude. It understands tickets
whose acceptance criteria give examples like `` `slugify("A B")` returns `"a-b"` ``. Try writing your own
case: copy a folder under `phase0/cases/`, edit `ticket.md` and `pr/`, and run `blindcheck demo <folder>`.

## B. Same demo with Claude

```bash
export ANTHROPIC_API_KEY=sk-ant-...
```

```bash
blindcheck demo phase0/cases/02-slugify-missing-edge-case
```

Now the interpreter uses Claude Sonnet 5.5, test generation uses Claude Opus 5.5, and claim extraction uses
Claude Haiku 5.5. Override them with `BLINDCHECK_MODEL_INTERPRETER`, `BLINDCHECK_MODEL_TESTGEN` and
`BLINDCHECK_MODEL_CLAIMS`. Force offline mode with `BLINDCHECK_LLM=fake`. Add `--online` to let the dependency
checker query PyPI.

## C. Real GitHub App on a test repository

1. **Expose the server.** Deploy with `docker compose up` (copy `.env.example` to `.env` first), or run
   `blindcheck serve` behind a tunnel such as `cloudflared` or `ngrok`. Note the public URL.
2. **Register the App.** In GitHub, go to Settings → Developer settings → GitHub Apps → New. Use the
   permissions and events from `app.yml`:
   - contents: read
   - metadata: read
   - issues: write
   - pull requests: write
   - checks: write
   - events: issues, issue comment, pull request

   Set the webhook URL to `https://<your-host>/webhooks/github` and pick a webhook secret.
3. **Configure** `.env`:
   - `GITHUB_APP_ID`
   - `GITHUB_PRIVATE_KEY` (the PEM with `\n` escapes)
   - `GITHUB_WEBHOOK_SECRET`
   - `BLINDCHECK_VAULT_KEY` (from `blindcheck gen-key`)
   - `BLINDCHECK_TOKEN_SECRET` (32+ random characters)
   - `ANTHROPIC_API_KEY`

   The server refuses to start while these secrets are missing or left at their defaults. For a quick local
   trial only, `BLINDCHECK_DEV=1` relaxes that.
4. **Install the App** on a test repository that has a Python project with pytest.
5. **Add the workflow.** Copy `examples/customer-workflow.yml` to `.github/workflows/blindcheck.yml` in the
   test repo and set `server:` to your URL. The `uses:` line must point at a ref that contains this code:
   `@main` only works after the MVP is merged. Until then, use the branch it's on (for example `@dev` on
   your fork). Fork PRs get no OIDC token, so Blindcheck can't run on them. Their check closes as "could not
   verify" after 45 minutes.
6. **Optional: claim checking.** Copy `hooks/upload_transcript.py` into the repo, register it as a Claude Code
   `Stop` hook (instructions are in the file), and set `BLINDCHECK_URL` and `BLINDCHECK_TRANSCRIPT_KEY`
   (= the server's `BLINDCHECK_TRANSCRIPT_API_KEY`) on the developer's machine. That key can only upload
   transcripts. Never put `BLINDCHECK_RUNNER_API_KEY` on a machine where the agent runs: it would let the
   agent read the hidden tests.
7. **Try it:**
   - Open an issue with acceptance criteria and add the **`verify`** label. Blindcheck comments with the
     requirements and any questions.
   - Reply `/confirm`, or answer the questions (`R2: ...`) first. Only repository owners, members and
     collaborators can do this.
   - Let Claude Code implement it on a branch. Open a PR that says `Fixes #<issue>`.
   - The **Blindcheck** check runs, the Action runs the hidden tests, and the verdict appears as a PR comment.
     Push again and it re-runs.

## Feedback we'd like from the team

1. Did any verdict feel wrong? Which case, and what did you expect?
2. Is the PR comment clear at a glance? What would you remove?
3. Would you paste the "Copy for agent" block back into Claude Code as-is?
4. Is the `verify` label → `/confirm` step acceptable friction, or too much?
5. Which checker was most and least useful: hidden tests, tamper, claims, or dependencies?
6. Do you have a real agent PR we could add as a case (see `docs/phase0/README.md`)?
