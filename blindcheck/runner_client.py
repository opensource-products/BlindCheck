"""Step 20: the customer-side runner, executed by the Blindcheck GitHub Action.

Fetches hidden tests with a short-lived token, runs them plus the clean re-run,
deletes them (they only ever exist in a temp dir) and posts results back.
Every failure is raised as RunnerError so the CLI can keep the customer's CI green.
"""

from __future__ import annotations

import os
import time

import httpx

from . import runner
from .schemas import GeneratedSuite, RunReport

DEFAULT_WAIT_S = 1200  # longer than the worker's 900 s job timeout, so slow generation still lands


class RunnerError(RuntimeError):
    pass


def github_oidc_token(audience: str) -> str | None:
    url = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL")
    req_token = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not url or not req_token:
        return None
    r = httpx.get(url, params={"audience": audience}, headers={"Authorization": f"Bearer {req_token}"}, timeout=20)
    r.raise_for_status()
    return r.json()["value"]


def run(server: str, repo: str, pr_number: int, head_sha: str, project: str = ".",
        api_key: str | None = None, audience: str = "blindcheck", wait_s: int = DEFAULT_WAIT_S,
        timeout_s: int = 300, python: str | None = None, echo=print) -> dict:
    try:
        return _run(server, repo, pr_number, head_sha, project, api_key, audience, wait_s, timeout_s, python, echo)
    except RunnerError:
        raise
    except (httpx.HTTPError, ValueError, KeyError, TypeError, OSError) as exc:
        raise RunnerError(f"{type(exc).__name__}: {exc}") from exc


def _run(server, repo, pr_number, head_sha, project, api_key, audience, wait_s, timeout_s, python, echo) -> dict:
    server = server.rstrip("/")
    auth = api_key or github_oidc_token(audience)
    if not auth:
        raise RunnerError("no credentials: grant `id-token: write` to the job (fork PRs get no OIDC token), "
                          "or set BLINDCHECK_API_KEY for a self-hosted runner")
    http = httpx.Client(timeout=60)
    body = {"repo": repo, "pr_number": pr_number, "head_sha": head_sha}

    def manifest() -> dict:
        r = http.post(f"{server}/api/runner/manifest", json=body, headers={"Authorization": f"Bearer {auth}"})
        if r.status_code >= 400:
            raise RunnerError(f"manifest request failed: {r.status_code} {r.text[:300]}")
        return r.json()

    started = time.monotonic()
    while True:
        m = manifest()
        status = m.get("status")
        if status in ("ready", "completed"):
            break
        if status == "error":
            echo(f"Blindcheck could not prepare tests: {m.get('error')}")
            return m
        if status == "not_found" and time.monotonic() > started + 60:
            echo("No Blindcheck verification for this PR (no linked, confirmed ticket). Nothing to do.")
            return m
        if time.monotonic() > started + wait_s:
            raise RunnerError(f"timed out after {wait_s}s waiting for hidden tests (last status: {status})")
        time.sleep(5)

    token = m["token"]
    r = http.get(f"{server}/api/runner/tests", headers={"Authorization": f"Bearer {token}"})
    if r.status_code >= 400:
        raise RunnerError(f"could not fetch tests: {r.status_code} {r.text[:300]}")
    data = r.json()
    suite = GeneratedSuite.model_validate(data["suite"])
    restore = data.get("restore_files") or {}
    targets = data.get("restore_targets") or None
    overrides = data.get("base_conftests") or {}
    del data

    echo(f"Running {len(suite.tests)} hidden test file(s)…")
    report: RunReport = runner.run_hidden_tests(project, suite, timeout_s=timeout_s, python=python,
                                                overrides=overrides)
    if restore:
        echo(f"Clean re-run of {len(restore)} original test file(s)…")
        report.clean_rerun, report.clean_rerun_error = runner.clean_rerun(
            project, restore, timeout_s=timeout_s, python=python, targets=targets, overrides=overrides)
    del suite, restore

    # The runs may have outlasted the short-lived token: fetch a fresh one before reporting.
    fresh = manifest().get("token")
    r = http.post(f"{server}/api/runner/results", json=report.model_dump(mode="json"),
                  headers={"Authorization": f"Bearer {fresh or token}"})
    if r.status_code >= 400:
        raise RunnerError(f"could not upload results: {r.status_code} {r.text[:300]}")
    result = r.json()
    echo(f"Blindcheck verdict: {result.get('status')} — {result.get('summary')}")
    return result
