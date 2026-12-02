import pytest

from blindcheck import config, db, pipeline


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("BLINDCHECK_VAULT_DIR", str(tmp_path / "vault"))
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    monkeypatch.setenv("BLINDCHECK_LLM", "fake")
    monkeypatch.setenv("BLINDCHECK_OFFLINE", "1")
    monkeypatch.setenv("BLINDCHECK_TOKEN_SECRET", "test-secret")
    monkeypatch.delenv("GITHUB_WEBHOOK_SECRET", raising=False)
    monkeypatch.delenv("BLINDCHECK_RUNNER_API_KEY", raising=False)
    config.reset_settings()
    db.init_db("sqlite://")
    yield
    pipeline.set_github_factory(None)
    pipeline.set_llm_factory(None)
    config.reset_settings()
