"""Integration tests against real PostgreSQL and Redis/RQ.

Opt-in: set BLINDCHECK_TEST_DATABASE_URL (e.g. postgresql+psycopg://blindcheck:blindcheck@localhost/blindcheck_test)
and BLINDCHECK_TEST_REDIS_URL (e.g. redis://localhost:6379/15). CI provides both as service containers.
"""
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from blindcheck import config, db, pipeline, runner_client
from blindcheck.github import FakeGitHub
from blindcheck.local import read_ticket, read_tree

PG_URL = os.environ.get("BLINDCHECK_TEST_DATABASE_URL")
REDIS_URL = os.environ.get("BLINDCHECK_TEST_REDIS_URL")
CASES = Path(__file__).resolve().parents[2] / "phase0" / "cases"
REPO = "acme/integration"
BIG_ID = 30_000_000_000  # GitHub check-run IDs are around 3e10: needs BIGINT

pytestmark = pytest.mark.integration


@pytest.fixture
def postgres(monkeypatch):
    if not PG_URL:
        pytest.skip("BLINDCHECK_TEST_DATABASE_URL not set")
    monkeypatch.setenv("DATABASE_URL", PG_URL)
    monkeypatch.setenv("BLINDCHECK_DEV", "1")
    monkeypatch.setenv("BLINDCHECK_RUNNER_API_KEY", "runner-key")
    config.reset_settings()
    engine = db.init_db(PG_URL)
    db.Base.metadata.drop_all(engine)
    db.Base.metadata.create_all(engine)
    gh = FakeGitHub(first_id=BIG_ID)
    pipeline.set_github_factory(lambda _inst: gh)
    yield gh
    db.Base.metadata.drop_all(engine)
    engine.dispose()


def hook(client, event, payload):
    return client.post("/webhooks/github", content=json.dumps(payload),
                       headers={"X-GitHub-Event": event, "Content-Type": "application/json"})


def flow_payloads(case: Path, issue: int, pr: int):
    title, body = read_ticket(case)
    base = {"repository": {"full_name": REPO}, "installation": {"id": BIG_ID}}
    return [
        ("issues", {**base, "action": "labeled", "label": {"name": "verify"},
                    "issue": {"number": issue, "title": title, "body": body, "labels": [{"name": "verify"}]}}),
        ("issue_comment", {**base, "action": "created", "issue": {"number": issue},
                           "comment": {"body": "/confirm", "author_association": "OWNER",
                                       "user": {"login": "dev", "type": "User"}}}),
        ("pull_request", {**base, "action": "opened",
                          "pull_request": {"number": pr, "body": f"Fixes #{issue}",
                                           "head": {"sha": "head", "ref": "agent"}, "base": {"sha": "base"}}}),
    ]


def test_full_flow_on_postgres_with_github_sized_ids(postgres, monkeypatch):
    gh = postgres
    case = CASES / "02-slugify-missing-edge-case"
    gh.trees[(REPO, "base")] = read_tree(case / "base")
    gh.trees[(REPO, "head")] = read_tree(case / "pr")
    from blindcheck.app import app

    with TestClient(app) as client:
        for event, payload in flow_payloads(case, 7, 8):
            assert hook(client, event, payload).status_code == 200
        monkeypatch.setattr(runner_client.httpx, "Client", lambda **_kw: client)
        result = runner_client.run("http://testserver", REPO, 8, "head", project=str(case / "pr"),
                                   api_key="runner-key", echo=lambda *_: None)
    assert result["status"] == "fail"
    with db.session_scope() as s:
        v = s.query(db.Verification).one()
        t = s.query(db.Ticket).one()
        assert v.check_run_id > 2**31 and v.installation_id == BIG_ID and t.comment_id > 2**31
        assert v.status == "completed" and v.verdict["status"] == "fail"


def test_webhooks_go_through_redis_queue(postgres, monkeypatch):
    if not REDIS_URL:
        pytest.skip("BLINDCHECK_TEST_REDIS_URL not set")
    from redis import Redis
    from rq import Queue, SimpleWorker

    gh = postgres
    monkeypatch.setenv("REDIS_URL", REDIS_URL)
    monkeypatch.setenv("BLINDCHECK_QUEUE", "rq")
    config.reset_settings()
    conn = Redis.from_url(REDIS_URL)
    queue = Queue("blindcheck", connection=conn)
    queue.empty()
    case = CASES / "01-slugify-clean"
    from blindcheck.app import app

    with TestClient(app) as client:
        event, payload = flow_payloads(case, 3, 4)[0]
        assert hook(client, event, payload).json() == {"queued": "interpret"}
        assert gh.comments_on(REPO, 3) == [], "the webhook only enqueues; the worker does the work"
        assert queue.count == 1
        SimpleWorker([queue], connection=conn).work(burst=True)  # same process, so test fakes apply
    comments = gh.comments_on(REPO, 3)
    assert len(comments) == 1 and "proposed requirements" in comments[0]
    queue.empty()
