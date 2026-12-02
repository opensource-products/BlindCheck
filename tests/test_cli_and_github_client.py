import io
import json
import tarfile
from pathlib import Path

import httpx

from blindcheck.cli import main
from blindcheck.github import GitHubClient, snapshot_from_tarball

CASES = Path(__file__).resolve().parent.parent / "phase0" / "cases"


def test_cli_demo_and_concierge(tmp_path, capsys):
    assert main(["demo", str(CASES / "01-slugify-clean")]) == 0
    out = capsys.readouterr().out
    assert "Blindcheck: Pass" in out and "✓ expected" in out
    assert main(["concierge", str(CASES), "--out", str(tmp_path)]) == 0
    assert (tmp_path / "results.csv").exists() and (tmp_path / "summary.md").exists()
    assert main(["gen-key"]) == 0
    (tmp_path / "empty").mkdir()
    assert main(["demo", str(tmp_path / "empty")]) == 2


def make_tarball(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(f"acme-shop-abc123/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def test_snapshot_keeps_only_relevant_text_files():
    snap = snapshot_from_tarball(make_tarball({
        "pkg/a.py": b"x = 1\n", "requirements.txt": b"flask\n", "README.md": b"# hi",
        "img.py": b"\xff\xfe", "pyproject.toml": b"[project]\n",
    }))
    assert snap == {"pkg/a.py": "x = 1\n", "requirements.txt": "flask\n", "pyproject.toml": "[project]\n"}


def test_github_client_calls():
    calls = []

    def handler(request: httpx.Request):
        calls.append((request.method, request.url.path, json.loads(request.content or b"null")))
        path = request.url.path
        if path.endswith("/comments") and request.method == "GET":
            return httpx.Response(200, json=[{"id": 5, "body": "<!-- m -->", "user": {"type": "Bot"}}])
        if path.endswith("/comments"):
            return httpx.Response(201, json={"id": 9})
        if path.endswith("/check-runs"):
            return httpx.Response(201, json={"id": 77})
        if "/tarball/" in path:
            return httpx.Response(200, content=make_tarball({"m.py": b"def f():\n    pass\n"}))
        return httpx.Response(200, json={"title": "T", "body": "B"})

    gh = GitHubClient("tok")
    gh.http = httpx.Client(base_url="https://api.github.com", transport=httpx.MockTransport(handler))
    assert gh.create_comment("a/b", 1, "hi") == 9
    assert gh.find_comment("a/b", 1, "<!-- m -->") == 5
    gh.update_comment("a/b", 5, "new")
    assert gh.create_check_run("a/b", "sha", "in_progress", "t", "s") == 77
    gh.update_check_run("a/b", 77, "completed", "t", "s", conclusion="success", text="md")
    assert gh.get_issue("a/b", 1)["title"] == "T"
    assert gh.snapshot("a/b", "sha") == {"m.py": "def f():\n    pass\n"}
    methods = [c[0] for c in calls]
    assert methods.count("PATCH") == 2
    assert [c[2] for c in calls if "check-runs/77" in c[1]][0]["conclusion"] == "success"
