"""Background jobs: Redis + RQ in production, in-process for local runs."""

from __future__ import annotations

import importlib
import logging
from typing import Any

from .config import get_settings

log = logging.getLogger("blindcheck.jobs")


def _resolve(path: str):
    module, _, name = path.rpartition(".")
    return getattr(importlib.import_module(module), name)


def run_job(path: str, kwargs: dict[str, Any]) -> Any:
    """Entry point executed by workers (and inline)."""
    try:
        return _resolve(path)(**kwargs)
    except Exception:
        log.exception("job %s failed", path)
        raise


def enqueue(path: str, background=None, **kwargs: Any) -> None:
    """Queue `path(**kwargs)`. `background` is a FastAPI BackgroundTasks for inline mode."""
    settings = get_settings()
    if settings.queue_mode == "rq" and settings.redis_url:
        from redis import Redis
        from rq import Queue

        Queue("blindcheck", connection=Redis.from_url(settings.redis_url)).enqueue(
            run_job, path, kwargs, job_timeout=900
        )
    elif background is not None:
        background.add_task(run_job, path, kwargs)
    else:
        run_job(path, kwargs)


def start_worker() -> None:  # pragma: no cover - needs Redis
    from redis import Redis
    from rq import Queue, Worker

    settings = get_settings()
    conn = Redis.from_url(settings.redis_url)
    Worker([Queue("blindcheck", connection=conn)], connection=conn).work()
