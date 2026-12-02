"""Step 12: FastAPI service - GitHub webhooks, runner API, transcript upload."""

from __future__ import annotations

import asyncio
import fnmatch
import hashlib
import hmac
import json
import logging
from contextlib import asynccontextmanager
from functools import lru_cache

import jwt
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel

from . import db, pipeline
from .config import get_settings
from .jobs import enqueue
from .logging_setup import setup_logging
from .schemas import RunReport
from .vault import VaultError, verify_token

log = logging.getLogger("blindcheck.app")
GITHUB_OIDC_ISSUER = "https://token.actions.githubusercontent.com"



@asynccontextmanager
async def lifespan(_app: FastAPI):
    setup_logging()
    settings = get_settings()
    problems = settings.production_problems()
    if problems and not settings.dev_mode:
        raise RuntimeError("Refusing to start with insecure settings (set BLINDCHECK_DEV=1 for local use): "
                           + "; ".join(problems))
    for p in problems:
        log.warning("dev mode: %s", p)
    db.init_db()
    sweeper = asyncio.create_task(_sweep_forever(settings.sweep_interval_s)) if settings.sweep_interval_s > 0 else None
    yield
    if sweeper:
        sweeper.cancel()


async def _sweep_forever(interval_s: int) -> None:
    """Close check runs whose runner never reported, so no check spins forever."""
    while True:
        await asyncio.sleep(interval_s)
        try:
            await asyncio.to_thread(pipeline.sweep_stale)
        except Exception:
            log.exception("sweep failed")


app = FastAPI(title="Blindcheck", version="0.1.0", lifespan=lifespan)


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


# =========================================================================== webhooks


def verify_signature(secret: str, body: bytes, signature: str | None) -> bool:
    if not signature or not signature.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


@app.post("/webhooks/github")
async def github_webhook(
    request: Request,
    background: BackgroundTasks,
    x_github_event: str = Header(default=""),
    x_hub_signature_256: str | None = Header(default=None),
) -> dict:
    settings = get_settings()
    body = await request.body()
    if settings.github_webhook_secret:
        if not verify_signature(settings.github_webhook_secret, body, x_hub_signature_256):
            raise HTTPException(401, "bad signature")
    elif not settings.dev_mode:
        raise HTTPException(503, "GITHUB_WEBHOOK_SECRET is not configured")
    try:
        payload = json.loads(body)
        if not isinstance(payload, dict):
            raise ValueError("payload must be an object")
        return dispatch(x_github_event, payload, background)
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(400, f"malformed webhook payload: {type(exc).__name__}") from exc


def dispatch(event: str, payload: dict, background: BackgroundTasks | None = None) -> dict:
    settings = get_settings()
    repo = (payload.get("repository") or {}).get("full_name", "")
    installation = (payload.get("installation") or {}).get("id")
    action = payload.get("action", "")

    if event == "ping":
        return {"ok": True, "pong": True}

    if event == "issues":
        issue = payload["issue"]
        if "pull_request" in issue:
            return {"ignored": "pull request"}
        labels = {lbl["name"] for lbl in issue.get("labels", [])}
        args = dict(repo=repo, number=issue["number"], title=issue.get("title", ""), body=issue.get("body") or "",
                    installation_id=installation)
        if action == "labeled" and (payload.get("label") or {}).get("name") == settings.verify_label:
            enqueue("blindcheck.pipeline.handle_issue_labeled", background, **args)
            return {"queued": "interpret"}
        if action == "edited" and settings.verify_label in labels:
            enqueue("blindcheck.pipeline.handle_issue_edited", background, **args)
            return {"queued": "reinterpret"}
        return {"ignored": f"issues.{action}"}

    if event == "issue_comment" and action == "created":
        comment = payload["comment"]
        if (comment.get("user") or {}).get("type") == "Bot":
            return {"ignored": "bot comment"}
        issue = payload["issue"]
        if "pull_request" in issue:
            return {"ignored": "pr comment"}
        enqueue("blindcheck.pipeline.handle_issue_comment", background, repo=repo, number=issue["number"],
                comment=comment.get("body") or "", author=(comment.get("user") or {}).get("login", ""),
                installation_id=installation, association=comment.get("author_association") or "")
        return {"queued": "comment"}

    if event == "pull_request" and action in {"opened", "synchronize", "reopened", "edited", "ready_for_review"}:
        pr = payload["pull_request"]
        enqueue("blindcheck.pipeline.handle_pull_request", background, repo=repo, pr_number=pr["number"],
                head_sha=pr["head"]["sha"], base_sha=pr["base"]["sha"], head_branch=pr["head"].get("ref", ""),
                pr_body=pr.get("body") or "", installation_id=installation)
        return {"queued": "verify"}

    return {"ignored": f"{event}.{action}"}


# =========================================================================== runner API


@lru_cache(maxsize=1)
def _jwks_client() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"{GITHUB_OIDC_ISSUER}/.well-known/jwks")


def authenticate_runner(authorization: str | None, repo: str) -> None:
    """Accept a GitHub Actions OIDC token for `repo`, or the static runner key (dev/self-hosted)."""
    settings = get_settings()
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "missing bearer token")
    token = authorization.split(" ", 1)[1].strip()
    raw = token.encode("utf-8", "replace")
    if settings.dev_mode and settings.runner_api_key and hmac.compare_digest(raw, settings.runner_api_key.encode()):
        return
    for pattern, key in settings.runner_key_scopes():
        if hmac.compare_digest(raw, key.encode()):
            if fnmatch.fnmatchcase(repo.lower(), pattern.lower()):
                return
            raise HTTPException(403, "this runner key is not valid for that repository")
    try:
        signing_key = _jwks_client().get_signing_key_from_jwt(token)
        claims = jwt.decode(token, signing_key.key, algorithms=["RS256"], audience=settings.oidc_audience,
                            issuer=GITHUB_OIDC_ISSUER)
    except jwt.PyJWTError as exc:
        raise HTTPException(401, f"invalid token: {exc}") from exc
    if claims.get("repository") != repo:
        raise HTTPException(403, "token is for a different repository")


def _short_lived(authorization: str | None = Header(default=None)) -> dict:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "missing bearer token")
    try:
        claims = verify_token(authorization.split(" ", 1)[1].strip())
    except VaultError as exc:
        raise HTTPException(401, str(exc)) from exc
    if claims.get("scope") != "runner":
        raise HTTPException(403, "wrong token scope")
    return claims


class ManifestRequest(BaseModel):
    repo: str
    pr_number: int
    head_sha: str


@app.post("/api/runner/manifest")
def runner_manifest(req: ManifestRequest, authorization: str | None = Header(default=None)) -> dict:
    authenticate_runner(authorization, req.repo)
    return pipeline.runner_manifest(req.repo, req.pr_number, req.head_sha)


@app.get("/api/runner/tests")
def runner_tests(claims: dict = Depends(_short_lived)) -> dict:
    try:
        suite, restore, targets, conftests = pipeline.runner_tests(int(claims["vid"]))
    except VaultError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"suite": suite.model_dump(mode="json"), "restore_files": restore, "restore_targets": targets,
            "base_conftests": conftests}


@app.post("/api/runner/results")
def runner_results(report: RunReport, claims: dict = Depends(_short_lived)) -> dict:
    verdict = pipeline.complete_verification(int(claims["vid"]), report)
    if verdict is None:
        raise HTTPException(404, "verification not found")
    return {"status": verdict.status.value, "summary": verdict.summary}


# =========================================================================== transcripts (step 23)


class TranscriptUpload(BaseModel):
    repo: str
    branch: str
    transcript: str


MAX_TRANSCRIPT_BYTES = 20_000_000


@app.post("/api/transcripts")
def upload_transcript(body: TranscriptUpload, authorization: str | None = Header(default=None)) -> dict:
    settings = get_settings()
    token = (authorization or "").split(" ", 1)[-1].strip().encode("utf-8", "replace")
    key = settings.transcript_api_key.encode()
    if not key or not hmac.compare_digest(token, key):
        raise HTTPException(401, "invalid API key")
    if len(body.transcript.encode()) > MAX_TRANSCRIPT_BYTES:
        raise HTTPException(413, "transcript too large")
    return {"id": pipeline.store_transcript(body.repo, body.branch, body.transcript)}
