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


DEV_TOKEN_SECRET = "dev-insecure-secret"


@dataclass(frozen=True)
class Settings:
    # Storage
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", "sqlite:///./blindcheck.db"))
    redis_url: str = field(default_factory=lambda: _env("REDIS_URL"))
    queue_mode: str = field(default_factory=lambda: _env("BLINDCHECK_QUEUE", "inline"))  # inline | rq

    # Hidden test vault
    vault_dir: str = field(default_factory=lambda: _env("BLINDCHECK_VAULT_DIR", "./.blindcheck/vault"))
    vault_key: str = field(default_factory=lambda: _env("BLINDCHECK_VAULT_KEY"))  # Fernet key, base64
    token_secret: str = field(default_factory=lambda: _env("BLINDCHECK_TOKEN_SECRET", DEV_TOKEN_SECRET))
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
    # Static runner key for any repo: dev mode only. Never put it on a developer machine.
    runner_api_key: str = field(default_factory=lambda: _env("BLINDCHECK_RUNNER_API_KEY"))
    # Per-repo keys for self-hosted CI without OIDC: "owner/repo=key,owner/*=key2"
    runner_keys: str = field(default_factory=lambda: _env("BLINDCHECK_RUNNER_KEYS"))
    sweep_interval_s: int = field(default_factory=lambda: int(_env("BLINDCHECK_SWEEP_INTERVAL", "300")))
    # Separate key for the Claude Code transcript hook (lives on developer machines; grants upload only).
    transcript_api_key: str = field(default_factory=lambda: _env("BLINDCHECK_TRANSCRIPT_API_KEY"))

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

    def production_problems(self) -> list[str]:
        """Settings that must not be left at their insecure defaults outside dev mode."""
        problems = []
        if self.token_secret in ("", DEV_TOKEN_SECRET) or len(self.token_secret) < 32:
            problems.append("BLINDCHECK_TOKEN_SECRET must be set to a random string of 32+ characters")
        if not self.vault_key:
            problems.append("BLINDCHECK_VAULT_KEY must be set (run `blindcheck gen-key`)")
        if not self.github_webhook_secret:
            problems.append("GITHUB_WEBHOOK_SECRET must be set")
        if self.transcript_api_key and self.transcript_api_key == self.runner_api_key:
            problems.append("BLINDCHECK_TRANSCRIPT_API_KEY must differ from BLINDCHECK_RUNNER_API_KEY")
        return problems

    def runner_key_scopes(self) -> list[tuple[str, str]]:
        """[(repo pattern, key)] from BLINDCHECK_RUNNER_KEYS."""
        out = []
        for item in self.runner_keys.split(","):
            pattern, sep, key = item.strip().partition("=")
            if sep and pattern and key:
                out.append((pattern.strip(), key.strip()))
        return out

    @property
    def has_anthropic_credentials(self) -> bool:
        return bool(_env("ANTHROPIC_API_KEY") or _env("ANTHROPIC_AUTH_TOKEN"))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings() -> None:
    """Drop the cached settings (tests change env vars between cases)."""
    get_settings.cache_clear()
