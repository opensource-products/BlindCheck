"""Structured logging and optional Sentry error reporting."""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime

from .config import get_settings


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(UTC).isoformat(timespec="seconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key in ("repo", "issue", "pr", "sha", "verification_id"):
            if hasattr(record, key):
                payload[key] = getattr(record, key)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload)


_configured = False


def setup_logging(json_logs: bool = True) -> None:
    global _configured
    if _configured:
        return
    settings = get_settings()
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter() if json_logs else logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger("blindcheck")
    root.addHandler(handler)
    root.setLevel(settings.log_level.upper())
    root.propagate = False
    if settings.sentry_dsn:
        try:
            import sentry_sdk  # type: ignore[import-not-found]

            sentry_sdk.init(dsn=settings.sentry_dsn, traces_sample_rate=0.0)
        except ImportError:
            root.warning("SENTRY_DSN set but sentry-sdk is not installed")
    _configured = True
