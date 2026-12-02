# BlindCheck

Blindcheck is an independent verifier for AI coding agents: **the agent that writes the code never grades its
own work.** It checks each agent-written pull request against the original ticket, using acceptance tests the
agent never saw.

Four checks on every PR:

| Check | What it catches | How |
|---|---|---|
| **Hidden acceptance tests** | "Almost right" code, missed requirements | Tests are generated from the *locked* ticket requirements and the code's public interface (never its bodies), stored encrypted, and run in your CI |
| **Test tampering** | Weakened asserts, new `skip`/`xfail`, deleted tests, edited expected values | AST diff of the test files, then a **clean re-run** of the original tests against the new code |
| **Claim checking** | "All tests pass" with no evidence, or with `pytest \| tail` | The agent's Claude Code session log |
| **Dependency checking** | Typosquats, hallucinated or brand-new packages | Lockfile/requirements diff + PyPI + near-typo detection |

The result is one PR comment, a pass / warn / fail check, and a **copy-for-agent** block you can paste back
into Claude Code. When Blindcheck is unsure it says **could not verify**, never fail.

```
issue + "verify" label → requirements comment → /confirm (locked)
PR "Fixes #N" → interface (ast) → hidden tests → encrypted vault
GitHub Action → run hidden tests + clean re-run → checkers → verdict comment + check
```

## Try it in 2 minutes (no API key, no GitHub)

```bash
python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"
```

```bash
blindcheck demo phase0/cases/04-cart-weakened-test
```

```bash
blindcheck demo
```

The first command shows a verdict comment for one case; the second runs all 20 Phase 0 cases. See
**[docs/QUICKSTART.md](docs/QUICKSTART.md)** for running with Claude and for a real GitHub App setup.

## Status

| Phase | State |
|---|---|
| 0. Validate | 20 synthetic concierge cases + results (`phase0/`, [write-up](docs/phase0/README.md)). Interviews pending. |
| 1. Design | [Spec](docs/phase1-spec.md): scope, seven-part architecture, where tests run, stack |
| 2. MVP | Built: GitHub App, interpreter, test generator, vault, runner Action, three checkers, verdict engine |
| 3+ | Next: accuracy lab on real PRs, design partners |

Phase 0 synthetic results: 11/11 planted gaps caught, 0/9 false alarms (in both automated and hand-written
modes).

## Quality gates

| Check | Where |
|---|---|
| ruff + mypy | CI, every push |
| Unit, end-to-end and golden snapshot tests, 85% branch-coverage gate | CI, every push |
| Phase 0 accuracy regression (all 20 cases keep their expected verdict) | CI, every push |
| Integration on real PostgreSQL + Redis/RQ | CI service containers |
| Docker build + smoke test (non-root, health check) | CI, every push |
| Mutation testing (mutmut) with a score gate | weekly + on demand |

Details: [docs/testing.md](docs/testing.md). Contributing: [CONTRIBUTING.md](CONTRIBUTING.md). Security:
[SECURITY.md](SECURITY.md).

## Repository layout

```
blindcheck/            the service
  app.py               FastAPI: GitHub webhooks, runner API, transcript upload
  pipeline.py          orchestration of the seven parts
  interpreter.py       ticket → requirements → /confirm → locked
  interface.py         public interface extraction with ast
  testgen.py           generate + validate + regenerate hidden tests
  vault.py             encrypted test storage, short-lived tokens
  runner.py            pytest runs, clean re-run, "could not verify" handling
  runner_client.py     the customer-CI side (used by the Action)
  checkers/            tamper.py, claims.py, deps.py
  verdict.py           PR comment, check status, copy-for-agent block
  llm.py               Claude (anthropic SDK) + offline rule-based stand-in
  local.py, cli.py     `blindcheck demo|concierge|serve|worker|run`
action/action.yml      GitHub Action customers add to their repo
hooks/                 Claude Code Stop hook that uploads the session log
phase0/                synthetic cases + concierge results
docs/                  spec, Phase 0 write-up, quickstart
```

## Configuration

All settings are environment variables. See `.env.example` and `blindcheck/config.py`. Key ones:
`ANTHROPIC_API_KEY`, `GITHUB_APP_ID`, `GITHUB_PRIVATE_KEY`, `GITHUB_WEBHOOK_SECRET`, `DATABASE_URL`,
`REDIS_URL` + `BLINDCHECK_QUEUE=rq`, `BLINDCHECK_VAULT_KEY`, `BLINDCHECK_TOKEN_SECRET`.

## License

MIT
