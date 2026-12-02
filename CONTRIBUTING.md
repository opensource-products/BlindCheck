# Contributing

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,queue,postgres]"
pre-commit install
```

Before opening a PR:

```bash
ruff check . && mypy blindcheck
pytest --cov=blindcheck --cov-fail-under=85
blindcheck demo -q          # all 20 Phase 0 cases must keep their expected verdict
```

See [docs/testing.md](docs/testing.md) for integration tests (real PostgreSQL/Redis) and mutation testing.

Rules of thumb:

- **False alarms are the worst bug.** A change that can turn a correct PR into "fail" needs a test proving it
  doesn't, ideally a new case under `phase0/cases/`.
- When unsure, report "could not verify", never "fail".
- Deterministic checks (tamper, dependencies, verdict rules) must not call a model.
- Keep secrets out of commits; configuration is environment variables only (`.env.example`).
