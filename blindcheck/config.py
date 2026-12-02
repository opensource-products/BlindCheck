"""Runtime configuration, read from environment variables.

Every setting has a local-friendly default so `blindcheck demo` works with no setup.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def _bool(name: str, default: bool = False) -> bool:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    # Storage
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", "sqlite:///./blindcheck.db"))
    redis_url: str = field(default_factory=lambda: _env("REDIS_URL"))
    queue_mode: str = field(default_factory=lambda: _env("BLINDCHECK_QUEUE", "inline"))  # inline | rq

    # Hidden test vault
    vault_dir: str = field(default_factory=lambda: _env("BLINDCHECK_VAULT_DIR", "./.blindcheck/vault"))
    vault_key: str = field(default_factory=lambda: _env("BLINDCHECK_VAULT_KEY"))  # Fernet key, base64
    token_secret: str = field(default_factory=lambda: _env("BLINDCHECK_TOKEN_SECRET", "dev-insecure-secret"))
    token_ttl_s: int = field(default_factory=lambda: int(_env("BLINDCHECK_TOKEN_TTL", "600")))

    # GitHub App
    github_app_id: str = field(default_factory=lambda: _env("GITHUB_APP_ID"))
    github_private_key: str = field(default_factory=lambda: _env("GITHUB_PRIVATE_KEY"))
    github_webhook_secret: str = field(default_factory=lambda: _env("GITHUB_WEBHOOK_SECRET"))
    github_api_url: str = field(default_factory=lambda: _env("GITHUB_API_URL", "https://api.github.com"))
    verify_label: str = field(default_factory=lambda: _env("BLINDCHECK_LABEL", "verify"))
    public_url: str = field(default_factory=lambda: _env("BLINDCHECK_PUBLIC_URL", "http://localhost:8000"))

    # Runner auth: GitHub Actions OIDC audience, plus an optional static key for local/dev
    oidc_audience: str = field(default_factory=lambda: _env("BLINDCHECK_OIDC_AUDIENCE", "blindcheck"))
    runner_api_key: str = field(default_factory=lambda: _env("BLINDCHECK_RUNNER_API_KEY"))

    # Claude
    llm_mode: str = field(default_factory=lambda: _env("BLINDCHECK_LLM", "auto"))  # auto | anthropic | fake
    model_interpreter: str = field(
        default_factory=lambda: _env("BLINDCHECK_MODEL_INTERPRETER", "claude-sonnet-5-5")
    )
    model_testgen: str = field(default_factory=lambda: _env("BLINDCHECK_MODEL_TESTGEN", "claude-opus-5-5"))
    model_claims: str = field(default_factory=lambda: _env("BLINDCHECK_MODEL_CLAIMS", "claude-haiku-5-5"))
    model_fallback: str = field(default_factory=lambda: _env("BLINDCHECK_MODEL_FALLBACK", "claude-opus-4-8"))
    testgen_max_attempts: int = field(default_factory=lambda: int(_env("BLINDCHECK_TESTGEN_ATTEMPTS", "3")))

    # Runner / checkers
    test_timeout_s: int = field(default_factory=lambda: int(_env("BLINDCHECK_TEST_TIMEOUT", "120")))
    dev_mode: bool = field(default_factory=lambda: _bool("BLINDCHECK_DEV", False))
    offline: bool = field(default_factory=lambda: _bool("BLINDCHECK_OFFLINE", False))
    sentry_dsn: str = field(default_factory=lambda: _env("SENTRY_DSN"))
    log_level: str = field(default_factory=lambda: _env("BLINDCHECK_LOG_LEVEL", "INFO"))

    @property
    def has_anthropic_credentials(self) -> bool:
        return bool(_env("ANTHROPIC_API_KEY") or _env("ANTHROPIC_AUTH_TOKEN"))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings() -> None:
    """Drop the cached settings (tests change env vars between cases)."""
    get_settings.cache_clear()
