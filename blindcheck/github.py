"""Step 11: GitHub App client - comments, check runs, code snapshots.

Permissions the App needs (minimal): contents:read, issues:write, pull_requests:write,
checks:write, metadata:read. Webhook events: issues, issue_comment, pull_request.
"""

from __future__ import annotations

import io
import tarfile
import time
from typing import Protocol

import httpx
import jwt

from .checkers.deps import is_dependency_file
from .config import Settings, get_settings

CHECK_NAME = "Blindcheck"
MAX_FILE_BYTES = 2_000_000
MAX_TARBALL_BYTES = 200_000_000
SNAPSHOT_SUFFIXES = (".py", ".txt", ".toml", ".cfg", ".ini", ".lock")


class GitHubAPI(Protocol):
    def get_issue(self, repo: str, number: int) -> dict: ...
    def create_comment(self, repo: str, number: int, body: str) -> int: ...
    def update_comment(self, repo: str, comment_id: int, body: str) -> None: ...
    def find_comment(self, repo: str, number: int, marker: str) -> int | None: ...
    def create_check_run(self, repo: str, head_sha: str, status: str, title: str, summary: str,
                         conclusion: str | None = None) -> int: ...
    def update_check_run(self, repo: str, check_run_id: int, status: str, title: str, summary: str,
                         conclusion: str | None = None, text: str | None = None) -> None: ...
    def snapshot(self, repo: str, sha: str) -> dict[str, str]: ...
    def merge_base(self, repo: str, base: str, head: str) -> str | None: ...


def keep_in_snapshot(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    if name in {"Pipfile", "sitecustomize.py"} or name.endswith(".pth"):
        return True
    if path.startswith(".github/workflows/") and name.endswith((".yml", ".yaml")):
        return True
    return name.endswith(SNAPSHOT_SUFFIXES) and (name.endswith(".py") or is_dependency_file(path) or name in {
        "pytest.ini", "setup.cfg", "tox.ini", "pyproject.toml"})


def snapshot_from_tarball(data: bytes) -> dict[str, str]:
    """Read Python sources, dependency and pytest config files from a GitHub tarball, in memory."""
    files: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar.getmembers():
            if not member.isfile() or member.size > MAX_FILE_BYTES:
                continue
            parts = member.name.split("/", 1)  # strip the "owner-repo-sha/" prefix
            if len(parts) != 2 or not keep_in_snapshot(parts[1]):
                continue
            fh = tar.extractfile(member)
            if fh is None:
                continue
            try:
                files[parts[1]] = fh.read().decode("utf-8")
            except UnicodeDecodeError:
                continue
    return files


class GitHubApp:
    """Authenticates as the App and hands out per-installation clients."""

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self._tokens: dict[int, tuple[str, float]] = {}

    def _app_jwt(self) -> str:
        now = int(time.time())
        payload = {"iat": now - 60, "exp": now + 9 * 60, "iss": self.settings.github_app_id}
        key = self.settings.github_private_key.replace("\\n", "\n")
        return jwt.encode(payload, key, algorithm="RS256")

    def installation_token(self, installation_id: int) -> str:
        cached = self._tokens.get(installation_id)
        if cached and cached[1] > time.time() + 60:
            return cached[0]
        r = httpx.post(
            f"{self.settings.github_api_url}/app/installations/{installation_id}/access_tokens",
            headers={"Authorization": f"Bearer {self._app_jwt()}", "Accept": "application/vnd.github+json"},
            timeout=20,
        )
        r.raise_for_status()
        token = r.json()["token"]
        self._tokens[installation_id] = (token, time.time() + 50 * 60)
        return token

    def client(self, installation_id: int) -> GitHubClient:
        return GitHubClient(self.installation_token(installation_id), self.settings.github_api_url)


class GitHubClient:
    def __init__(self, token: str, api_url: str = "https://api.github.com"):
        self.http = httpx.Client(
            base_url=api_url,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28"},
            timeout=30,
            follow_redirects=True,
        )

    def _req(self, method: str, url: str, **kw) -> httpx.Response:
        r = self.http.request(method, url, **kw)
        r.raise_for_status()
        return r

    def get_issue(self, repo, number):
        return self._req("GET", f"/repos/{repo}/issues/{number}").json()

    def create_comment(self, repo, number, body):
        return self._req("POST", f"/repos/{repo}/issues/{number}/comments", json={"body": body}).json()["id"]

    def update_comment(self, repo, comment_id, body):
        self._req("PATCH", f"/repos/{repo}/issues/comments/{comment_id}", json={"body": body})

    def find_comment(self, repo, number, marker):
        page = 1
        while page <= 10:
            items = self._req("GET", f"/repos/{repo}/issues/{number}/comments",
                              params={"per_page": 100, "page": page}).json()
            for c in items:
                if marker in (c.get("body") or "") and (c.get("user") or {}).get("type") == "Bot":
                    return c["id"]
            if len(items) < 100:
                return None
            page += 1
        return None

    def create_check_run(self, repo, head_sha, status, title, summary, conclusion=None):
        body = {"name": CHECK_NAME, "head_sha": head_sha, "status": status,
                "output": {"title": title, "summary": summary}}
        if conclusion:
            body["conclusion"] = conclusion
        return self._req("POST", f"/repos/{repo}/check-runs", json=body).json()["id"]

    def update_check_run(self, repo, check_run_id, status, title, summary, conclusion=None, text=None):
        output = {"title": title, "summary": summary[:65000]}
        if text:
            output["text"] = text[:65000]
        body: dict = {"status": status, "output": output}
        if conclusion:
            body["conclusion"] = conclusion
        self._req("PATCH", f"/repos/{repo}/check-runs/{check_run_id}", json=body)

    def merge_base(self, repo, base, head):
        data = self._req("GET", f"/repos/{repo}/compare/{base}...{head}").json()
        return (data.get("merge_base_commit") or {}).get("sha")

    def snapshot(self, repo, sha):
        chunks, size = [], 0
        with self.http.stream("GET", f"/repos/{repo}/tarball/{sha}") as r:
            r.raise_for_status()
            for chunk in r.iter_bytes():
                size += len(chunk)
                if size > MAX_TARBALL_BYTES:
                    raise RuntimeError(f"repository tarball exceeds {MAX_TARBALL_BYTES // 1_000_000} MB")
                chunks.append(chunk)
        return snapshot_from_tarball(b"".join(chunks))


class FakeGitHub:
    """In-memory GitHub for tests and local demos."""

    def __init__(self, first_id: int = 1000):
        self.issues: dict[tuple[str, int], dict] = {}
        self.comments: dict[int, dict] = {}
        self.check_runs: dict[int, dict] = {}
        self.trees: dict[tuple[str, str], dict[str, str]] = {}
        self.merge_bases: dict[tuple[str, str, str], str] = {}
        self._next = first_id  # real GitHub check-run and comment IDs are already above 2**31

    def _id(self) -> int:
        self._next += 1
        return self._next

    def get_issue(self, repo, number):
        return self.issues.get((repo, number), {"title": "", "body": ""})

    def create_comment(self, repo, number, body):
        cid = self._id()
        self.comments[cid] = {"repo": repo, "number": number, "body": body}
        return cid

    def update_comment(self, repo, comment_id, body):
        self.comments[comment_id]["body"] = body

    def find_comment(self, repo, number, marker):
        for cid, c in self.comments.items():
            if c["repo"] == repo and c["number"] == number and marker in c["body"]:
                return cid
        return None

    def create_check_run(self, repo, head_sha, status, title, summary, conclusion=None):
        if status == "completed" and not conclusion:
            raise ValueError("GitHub requires a conclusion for completed check runs (HTTP 422)")
        rid = self._id()
        self.check_runs[rid] = {"repo": repo, "head_sha": head_sha, "status": status, "title": title,
                                "summary": summary, "conclusion": conclusion}
        return rid

    def update_check_run(self, repo, check_run_id, status, title, summary, conclusion=None, text=None):
        self.check_runs[check_run_id].update(status=status, title=title, summary=summary, conclusion=conclusion,
                                             text=text)

    def snapshot(self, repo, sha):
        return dict(self.trees.get((repo, sha), {}))

    def merge_base(self, repo, base, head):
        return self.merge_bases.get((repo, base, head), base)

    def comments_on(self, repo: str, number: int) -> list[str]:
        return [c["body"] for c in self.comments.values() if c["repo"] == repo and c["number"] == number]
