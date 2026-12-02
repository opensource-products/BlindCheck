"""Step 20: the customer-side runner, executed by the Blindcheck GitHub Action.

Fetches hidden tests with a short-lived token, runs them plus the clean re-run,
deletes them (they only ever exist in a temp dir) and posts results back.
"""

from __future__ import annotations

import os
import time

import httpx

from . import runner
from .schemas import GeneratedSuite, RunReport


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
        api_key: str | None = None, audience: str = "blindcheck", wait_s: int = 600,
        timeout_s: int = 300, python: str | None = None, echo=print) -> dict:
    server = server.rstrip("/")
    auth = api_key or github_oidc_token(audience)
    if not auth:
        raise RunnerError("no credentials: set BLINDCHECK_API_KEY or grant `id-token: write` to the job")
    http = httpx.Client(timeout=60)

    started = time.monotonic()
    deadline = started + wait_s
    while True:
        r = http.post(f"{server}/api/runner/manifest", json={"repo": repo, "pr_number": pr_number,
                                                              "head_sha": head_sha},
                      headers={"Authorization": f"Bearer {auth}"})
        if r.status_code >= 400:
            raise RunnerError(f"manifest request failed: {r.status_code} {r.text[:300]}")
        manifest = r.json()
        status = manifest.get("status")
        if status in ("ready", "completed"):
            break
        if status == "error":
            echo(f"Blindcheck could not prepare tests: {manifest.get('error')}")
            return manifest
        if status == "not_found" and time.monotonic() > started + 60:
            echo("No Blindcheck verification for this PR (no linked, confirmed ticket). Nothing to do.")
            return manifest
        if time.monotonic() > deadline:
            raise RunnerError(f"timed out waiting for hidden tests (last status: {status})")
        time.sleep(5)

    token = manifest["token"]
    r = http.get(f"{server}/api/runner/tests", headers={"Authorization": f"Bearer {token}"})
    if r.status_code >= 400:
        raise RunnerError(f"could not fetch tests: {r.status_code} {r.text[:300]}")
    data = r.json()
    suite = GeneratedSuite.model_validate(data["suite"])
    restore = data.get("restore_files") or {}
    targets = data.get("restore_targets") or None
    del data

    echo(f"Running {len(suite.tests)} hidden test file(s)…")
    report: RunReport = runner.run_hidden_tests(project, suite, timeout_s=timeout_s, python=python)
    if restore:
        echo(f"Clean re-run of {len(restore)} original test file(s)…")
        report.clean_rerun, report.clean_rerun_error = runner.clean_rerun(project, restore, timeout_s=timeout_s,
                                                                         python=python, targets=targets)
    del suite, restore

    # The runs may have outlasted the short-lived token: fetch a fresh one before reporting.
    r = http.post(f"{server}/api/runner/manifest", json={"repo": repo, "pr_number": pr_number, "head_sha": head_sha},
                  headers={"Authorization": f"Bearer {auth}"})
    if r.status_code < 400 and r.json().get("token"):
        token = r.json()["token"]
    r = http.post(f"{server}/api/runner/results", json=report.model_dump(mode="json"),
                  headers={"Authorization": f"Bearer {token}"})
    if r.status_code >= 400:
        raise RunnerError(f"could not upload results: {r.status_code} {r.text[:300]}")
    result = r.json()
    echo(f"Blindcheck verdict: {result.get('status')} — {result.get('summary')}")
    return result
