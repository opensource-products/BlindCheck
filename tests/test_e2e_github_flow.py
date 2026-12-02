"""Ticket in, verdict on PR: the full GitHub App flow against an in-memory GitHub."""
import hashlib
import hmac
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from blindcheck import config, pipeline, runner_client
from blindcheck.app import app
from blindcheck.github import FakeGitHub
from blindcheck.llm import RuleBasedLLM
from blindcheck.local import read_ticket, read_tree

CASES = Path(__file__).resolve().parent.parent / "phase0" / "cases"
REPO = "acme/shop"


class CountingLLM(RuleBasedLLM):
    def __init__(self):
        self.testgen_calls = 0

    def generate_tests(self, *a, **kw):
        self.testgen_calls += 1
        return super().generate_tests(*a, **kw)


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("BLINDCHECK_DEV", "1")
    monkeypatch.setenv("BLINDCHECK_RUNNER_API_KEY", "runner-key")
    monkeypatch.setenv("BLINDCHECK_TRANSCRIPT_API_KEY", "transcript-key")
    config.reset_settings()
    gh = FakeGitHub()
    llm = CountingLLM()
    pipeline.set_github_factory(lambda _inst: gh)
    pipeline.set_llm_factory(lambda: llm)
    with TestClient(app) as client:
        yield client, gh, llm


def hook(client, event, payload, **headers):
    return client.post("/webhooks/github", content=json.dumps(payload),
                       headers={"X-GitHub-Event": event, "Content-Type": "application/json", **headers})


def issue_payload(action, number, title, body, label="verify"):
    return {"action": action, "repository": {"full_name": REPO}, "installation": {"id": 1},
            "label": {"name": label}, "issue": {"number": number, "title": title, "body": body,
                                                "labels": [{"name": label}]}}


def pr_payload(action, number, head, base, body, branch="agent/work"):
    return {"action": action, "repository": {"full_name": REPO}, "installation": {"id": 1},
            "pull_request": {"number": number, "body": body, "head": {"sha": head, "ref": branch},
                             "base": {"sha": base}}}


def run_runner(monkeypatch, client, project, pr, sha):
    monkeypatch.setattr(runner_client.httpx, "Client", lambda **_kw: client)
    return runner_client.run("http://testserver", REPO, pr, sha, project=str(project), api_key="runner-key",
                             echo=lambda *_: None)


def test_ticket_to_verdict(env, monkeypatch):
    client, gh, llm = env
    case = CASES / "02-slugify-missing-edge-case"
    title, body = read_ticket(case)

    # Step 13-14: label -> requirements comment
    assert hook(client, "issues", issue_payload("labeled", 7, title, body)).json() == {"queued": "interpret"}
    comments = gh.comments_on(REPO, 7)
    assert len(comments) == 1 and "proposed requirements" in comments[0] and "| R3 |" in comments[0]

    # A PR before confirmation gets a neutral check, no verification
    gh.trees[(REPO, "base1")] = read_tree(case / "base")
    gh.trees[(REPO, "head1")] = read_tree(case / "pr")
    hook(client, "pull_request", pr_payload("opened", 8, "head1", "base1", "Fixes #7"))
    assert [c["conclusion"] for c in gh.check_runs.values()] == ["neutral"]
    gh.check_runs.clear()

    # Step 15: /confirm locks the contract (same comment is updated, not duplicated)
    hook(client, "issue_comment", {"action": "created", "repository": {"full_name": REPO}, "installation": {"id": 1},
                                   "issue": {"number": 7}, "comment": {"body": "/confirm", "author_association": "OWNER",
                                                                               "user": {"login": "dev", "type": "User"}}})
    comments = gh.comments_on(REPO, 7)
    assert len(comments) == 1 and "requirements locked" in comments[0]

    # Step 16-19: PR opened -> hidden tests generated and vaulted
    hook(client, "pull_request", pr_payload("synchronize", 8, "head1", "base1", "Fixes #7"))
    (check,) = gh.check_runs.values()
    assert check["status"] == "in_progress" and "runner" in check["title"]

    # Step 20: runner fetches tests with a short-lived token, runs them, reports back
    result = run_runner(monkeypatch, client, case / "pr", 8, "head1")
    assert result["status"] == "fail"

    # Step 25-26: one verdict comment + failed check
    verdict = [c for c in gh.comments_on(REPO, 8) if "blindcheck:verdict" in c]
    assert len(verdict) == 1 and "❌" in verdict[0] and "Copy for agent" in verdict[0]
    assert check["status"] == "completed" and check["conclusion"] == "failure"

    # Step 27: a new commit with the same public interface reuses the vaulted tests
    gh.trees[(REPO, "head2")] = read_tree(CASES / "01-slugify-clean" / "pr")
    hook(client, "pull_request", pr_payload("synchronize", 8, "head2", "base1", "Fixes #7"))
    assert llm.testgen_calls == 1
    result = run_runner(monkeypatch, client, CASES / "01-slugify-clean" / "pr", 8, "head2")
    assert result["status"] == "pass"
    verdicts = [c for c in gh.comments_on(REPO, 8) if "blindcheck:verdict" in c]
    assert len(verdicts) == 1 and "✅" in verdicts[0], "the sticky verdict comment is updated in place"


def test_answers_flow_and_transcript(env, monkeypatch):
    client, gh, _ = env
    case = CASES / "15-temperature-clarified-clean"
    title, body = read_ticket(case)
    hook(client, "issues", issue_payload("labeled", 3, title, body))
    assert "Open questions" in gh.comments_on(REPO, 3)[0]
    answer = {"action": "created", "repository": {"full_name": REPO}, "installation": {"id": 1},
              "issue": {"number": 3}, "comment": {"body": (case / "answers.md").read_text(),
                                                  "author_association": "MEMBER",
                                                  "user": {"login": "dev", "type": "User"}}}
    hook(client, "issue_comment", answer)
    assert "Open questions" not in gh.comments_on(REPO, 3)[0]
    answer["comment"]["body"] = "/confirm"
    hook(client, "issue_comment", answer)

    transcript = (CASES / "16-wordcount-claim-without-evidence" / "transcript.jsonl").read_text()
    r = client.post("/api/transcripts", json={"repo": REPO, "branch": "issue-3-temp", "transcript": transcript},
                    headers={"Authorization": "Bearer transcript-key"})
    assert r.status_code == 200
    assert client.post("/api/transcripts", json={"repo": REPO, "branch": "x", "transcript": ""},
                       headers={"Authorization": "Bearer runner-key"}).status_code == 401, "keys are separate"
    assert client.post("/api/transcripts", json={"repo": REPO, "branch": "x", "transcript": ""},
                       headers={"Authorization": "Bearer wrong"}).status_code == 401

    gh.trees[(REPO, "b")] = read_tree(case / "base")
    gh.trees[(REPO, "h")] = read_tree(case / "pr")
    hook(client, "pull_request", pr_payload("opened", 4, "h", "b", "", branch="issue-3-temp"))  # linked by branch
    result = run_runner(monkeypatch, client, case / "pr", 4, "h")
    assert result["status"] == "warn"  # code is correct, but the claim had no evidence
    assert "no evidence" in [c for c in gh.comments_on(REPO, 4) if "verdict" in c][0]


def test_unlinked_pr_and_bot_comments_are_ignored(env):
    client, gh, _ = env
    assert hook(client, "pull_request", pr_payload("opened", 9, "h", "b", "no link here"))
    assert gh.check_runs == {}
    r = hook(client, "issue_comment", {"action": "created", "repository": {"full_name": REPO},
                                       "issue": {"number": 1}, "comment": {"body": "/confirm",
                                                                           "user": {"type": "Bot"}}})
    assert r.json() == {"ignored": "bot comment"}
    assert hook(client, "ping", {}).json()["pong"]


def test_runner_auth(env):
    client, _, _ = env
    body = {"repo": REPO, "pr_number": 1, "head_sha": "x"}
    assert client.post("/api/runner/manifest", json=body).status_code == 401
    assert client.post("/api/runner/manifest", json=body,
                       headers={"Authorization": "Bearer runner-key"}).json() == {"status": "not_found"}
    assert client.get("/api/runner/tests", headers={"Authorization": "Bearer forged.token"}).status_code == 401


def test_webhook_signature(monkeypatch):
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "s3cret")
    config.reset_settings()
    with TestClient(app) as client:
        payload = json.dumps({"zen": "hi"}).encode()
        sig = "sha256=" + hmac.new(b"s3cret", payload, hashlib.sha256).hexdigest()
        ok = client.post("/webhooks/github", content=payload,
                         headers={"X-GitHub-Event": "ping", "X-Hub-Signature-256": sig})
        assert ok.status_code == 200
        bad = client.post("/webhooks/github", content=payload,
                          headers={"X-GitHub-Event": "ping", "X-Hub-Signature-256": "sha256=00"})
        assert bad.status_code == 401
        assert client.post("/webhooks/github", content=b"not json",
                           headers={"X-GitHub-Event": "issues", "X-Hub-Signature-256": "sha256=" + hmac.new(
                               b"s3cret", b"not json", hashlib.sha256).hexdigest()}).status_code == 400


def test_refuses_to_start_with_insecure_defaults(monkeypatch):
    monkeypatch.delenv("BLINDCHECK_TOKEN_SECRET")
    monkeypatch.delenv("GITHUB_WEBHOOK_SECRET", raising=False)
    config.reset_settings()
    with pytest.raises(RuntimeError, match="insecure settings"):
        with TestClient(app):
            pass


def test_linked_issue_parsing():
    assert pipeline.linked_issue("This Fixes #12 and more") == 12
    assert pipeline.linked_issue("closes: #3") == 3
    assert pipeline.linked_issue("", "issue-45-add-thing") == 45
    assert pipeline.linked_issue("", "fix/issue-12-slugify") == 12
    assert pipeline.linked_issue("", "fix/12-slugify") is None
    assert pipeline.linked_issue("", "hotfix/2024-12-02") is None
    assert pipeline.linked_issue("", "feature/v2-update") is None
    assert pipeline.linked_issue("see #4") is None
    assert pipeline.linked_issue("", "2024-cleanup") is None


def comment_payload(number, body, association):
    return {"action": "created", "repository": {"full_name": REPO}, "installation": {"id": 1},
            "issue": {"number": number}, "comment": {"body": body, "author_association": association,
                                                     "user": {"login": "someone", "type": "User"}}}


def test_only_maintainers_can_confirm(env):
    client, gh, _ = env
    title, body = read_ticket(CASES / "01-slugify-clean")
    hook(client, "issues", issue_payload("labeled", 5, title, body))
    hook(client, "issue_comment", comment_payload(5, "/confirm", "NONE"))
    hook(client, "issue_comment", comment_payload(5, "/confirm", "CONTRIBUTOR"))
    assert "proposed requirements" in gh.comments_on(REPO, 5)[0]
    hook(client, "issue_comment", comment_payload(5, "/confirm", "COLLABORATOR"))
    assert "requirements locked" in gh.comments_on(REPO, 5)[0]


def test_preparation_error_is_reported_and_retried(env, monkeypatch):
    client, gh, _ = env
    case = CASES / "01-slugify-clean"
    title, body = read_ticket(case)
    hook(client, "issues", issue_payload("labeled", 6, title, body))
    hook(client, "issue_comment", comment_payload(6, "/confirm", "OWNER"))

    def broken_snapshot(repo, sha):
        raise ValueError("GitHub said no")

    gh.snapshot = broken_snapshot
    hook(client, "pull_request", pr_payload("opened", 10, "hx", "bx", "Fixes #6"))
    (check,) = gh.check_runs.values()
    assert check["status"] == "completed" and check["conclusion"] == "neutral", "never left spinning"
    assert pipeline.runner_manifest(REPO, 10, "hx")["status"] == "error"

    del gh.snapshot  # back to the real method
    gh.trees[(REPO, "bx")] = read_tree(case / "base")
    gh.trees[(REPO, "hx")] = read_tree(case / "pr")
    hook(client, "pull_request", pr_payload("synchronize", 10, "hx", "bx", "Fixes #6"))
    assert pipeline.runner_manifest(REPO, 10, "hx")["status"] == "ready", "an errored commit is retried"


def test_checker_crash_still_posts_a_verdict(env, monkeypatch):
    client, gh, _ = env
    case = CASES / "01-slugify-clean"
    title, body = read_ticket(case)
    hook(client, "issues", issue_payload("labeled", 11, title, body))
    hook(client, "issue_comment", comment_payload(11, "/confirm", "OWNER"))
    gh.trees[(REPO, "b")] = read_tree(case / "base")
    gh.trees[(REPO, "h")] = read_tree(case / "pr")
    hook(client, "pull_request", pr_payload("opened", 12, "h", "b", "Fixes #11"))

    def boom(*a, **kw):
        raise RuntimeError("checker bug")

    monkeypatch.setattr(pipeline, "finalize", boom)
    result = run_runner(monkeypatch, client, case / "pr", 12, "h")
    assert result["status"] == "could_not_verify"
    assert [c["conclusion"] for c in gh.check_runs.values()] == ["neutral"]


def test_stale_ready_check_is_closed_by_sweeper(env):
    import datetime as dt

    client, gh, _ = env
    case = CASES / "01-slugify-clean"
    title, body = read_ticket(case)
    hook(client, "issues", issue_payload("labeled", 20, title, body))
    hook(client, "issue_comment", comment_payload(20, "/confirm", "OWNER"))
    gh.trees[(REPO, "b")] = read_tree(case / "base")
    gh.trees[(REPO, "h")] = read_tree(case / "pr")
    hook(client, "pull_request", pr_payload("opened", 21, "h", "b", "Fixes #20"))
    (check,) = gh.check_runs.values()
    assert check["status"] == "in_progress"
    assert pipeline.sweep_stale() == 0, "fresh verifications are left alone"
    later = dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)
    assert pipeline.sweep_stale(now=later) == 1
    assert check["status"] == "completed" and check["conclusion"] == "neutral"
    assert "did not report" in check["summary"]


def test_diff_uses_merge_base(env, monkeypatch):
    client, gh, _ = env
    case = CASES / "01-slugify-clean"
    title, body = read_ticket(case)
    hook(client, "issues", issue_payload("labeled", 30, title, body))
    hook(client, "issue_comment", comment_payload(30, "/confirm", "OWNER"))
    gh.trees[(REPO, "mb")] = read_tree(case / "base")
    gh.trees[(REPO, "tip")] = {**read_tree(case / "base"), "tests/test_new_on_main.py": "def test_x():\n    assert 1\n"}
    gh.trees[(REPO, "h")] = read_tree(case / "pr")
    gh.merge_bases[(REPO, "tip", "h")] = "mb"
    hook(client, "pull_request", pr_payload("opened", 31, "h", "tip", "Fixes #30"))
    result = run_runner(monkeypatch, client, case / "pr", 31, "h")
    assert result["status"] == "pass", "tests added on main after the branch point are not 'deleted'"


def test_scoped_runner_keys(monkeypatch):
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "x")
    monkeypatch.setenv("BLINDCHECK_RUNNER_KEYS", "acme/*=team-key, other/repo=other-key")
    monkeypatch.setenv("BLINDCHECK_RUNNER_API_KEY", "global-key")
    config.reset_settings()
    with TestClient(app) as client:
        def call(repo, key):
            return client.post("/api/runner/manifest", json={"repo": repo, "pr_number": 1, "head_sha": "x"},
                               headers={"Authorization": f"Bearer {key}"}).status_code
        assert call("acme/shop", "team-key") == 200
        assert call("other/repo", "team-key") == 403
        assert call("acme/shop", "global-key") == 401, "the global key works in dev mode only"
