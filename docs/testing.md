# Testing

| Layer | Command | Runs in CI |
|---|---|---|
| Lint + types | `ruff check . && mypy blindcheck` | every push |
| Unit + end-to-end (in-memory GitHub, SQLite) | `pytest` | every push, 85% coverage gate |
| Phase 0 accuracy regression | `blindcheck demo -q` | every push |
| Integration (real PostgreSQL + Redis/RQ) | see below | every push (service containers) |
| Docker image | `docker build .` + smoke test | every push |
| Mutation testing | see below | weekly + on demand, 85% score gate (currently 86.0%) |

## Integration tests

They're skipped unless both URLs are set:

```bash
export BLINDCHECK_TEST_DATABASE_URL=postgresql+psycopg://blindcheck:blindcheck@localhost/blindcheck_test
export BLINDCHECK_TEST_REDIS_URL=redis://localhost:6379/15
pytest -m integration tests/integration
```

They run the whole ticket → verdict flow on PostgreSQL with GitHub-sized IDs (above 2³¹, so BIGINT columns
are exercised), and check that webhooks go through the Redis queue to an RQ worker.

## Mutation testing

Mutation testing changes the code in small ways (flips a comparison, removes a condition, changes a constant)
and checks that some test fails. A mutant that survives points at behaviour no test pins down. In Blindcheck,
that's a place where a verdict could change silently.

Scope (`[tool.mutmut]` in `pyproject.toml`): the deterministic decision logic, meaning the verdict rules, the
tamper, claim and dependency checkers, the interpreter, test validation, runner result parsing, interface
extraction and the vault.

```bash
mutmut run --max-children 8      # takes a while: thousands of mutants
mutmut export-cicd-stats
python scripts/mutation_gate.py --min-score 85
mutmut results                   # list survivors
mutmut show <mutant-name>        # see the diff of one survivor
```

Some survivors are equivalent mutants: changes that can't alter behaviour, such as log or message wording, or
the default of a parameter every caller passes. Those are acceptable; everything else should get a test.
