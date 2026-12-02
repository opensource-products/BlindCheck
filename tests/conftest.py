import pytest

from blindcheck import config, db, pipeline


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("BLINDCHECK_VAULT_DIR", str(tmp_path / "vault"))
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    monkeypatch.setenv("BLINDCHECK_LLM", "fake")
    monkeypatch.setenv("BLINDCHECK_OFFLINE", "1")
    monkeypatch.setenv("BLINDCHECK_SWEEP_INTERVAL", "0")
    monkeypatch.delenv("BLINDCHECK_RUNNER_KEYS", raising=False)
    monkeypatch.setenv("BLINDCHECK_TOKEN_SECRET", "test-secret-0123456789-0123456789-abcdef")
    monkeypatch.setenv("BLINDCHECK_VAULT_KEY", "gXdjYzn8B6QOgD7E1VtYcO5sLz3Oq7cnC1mq2ofNN4w=")
    monkeypatch.delenv("BLINDCHECK_DEV", raising=False)
    monkeypatch.delenv("BLINDCHECK_TRANSCRIPT_API_KEY", raising=False)
    monkeypatch.delenv("GITHUB_WEBHOOK_SECRET", raising=False)
    monkeypatch.delenv("BLINDCHECK_RUNNER_API_KEY", raising=False)
    config.reset_settings()
    db.init_db("sqlite://")
    yield
    pipeline.set_github_factory(None)
    pipeline.set_llm_factory(None)
    config.reset_settings()
