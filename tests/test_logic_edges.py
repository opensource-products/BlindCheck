"""Edge cases for the decision logic, written to kill surviving mutants (see docs/testing.md)."""
import base64
import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import PurePosixPath

import httpx
import pytest

from blindcheck import runner
from blindcheck.checkers import deps
from blindcheck.interface import importable_names, is_test_path, iter_source_files
from blindcheck.interpreter import apply_answers, interpret_ticket, is_confirm, looks_like_answers
from blindcheck.llm import RuleBasedLLM
from blindcheck.schemas import GeneratedSuite, GeneratedTest, Interpretation, Outcome, Requirement
from blindcheck.testgen import _dedupe_filenames, build_context, validate_test
from blindcheck.vault import LocalBlobStore, Vault, VaultError, issue_token, verify_token

# --------------------------------------------------------------------------- interpreter


class EchoLLM(RuleBasedLLM):
    """Returns requirements with messy IDs and records what it was called with."""

    def __init__(self, ids):
        self.ids, self.calls = ids, []

    def interpret(self, title, body, previous=None, answers=None):
        self.calls.append((title, body, previous, answers))
        return Interpretation(requirements=[Requirement(id=i, text=f"t{n}", testable=True)
                                            for n, i in enumerate(self.ids)])


def test_ids_are_normalised_unique_and_ordered():
    llm = EchoLLM(["r1", " R2 ", "", "R2", "X9", "R5", None or "R1"])
    interp = interpret_ticket(llm, "Title", None)
    assert [r.id for r in interp.requirements] == ["R1", "R2", "R3", "R4", "R5", "R6", "R7"]
    assert llm.calls[0][:2] == ("Title", "")


def test_duplicate_renumber_collision_appends_suffix():
    interp = interpret_ticket(EchoLLM(["R2", "R2", "R2"]), "T", "b")
    assert [r.id for r in interp.requirements] == ["R2", "R2b", "R3"]


def test_apply_answers_passes_everything_through():
    llm = EchoLLM(["R1"])
    prev = Interpretation(requirements=[])
    apply_answers(llm, "T", None, prev, "R1: x")
    assert llm.calls[0] == ("T", "", prev, "R1: x")


def test_commands_are_case_and_whitespace_tolerant():
    assert is_confirm("  /CONFIRM") and not is_confirm(None) and not is_confirm("")
    assert looks_like_answers("r3 - something") and looks_like_answers("ok\n * R2: x")
    assert not looks_like_answers(None) and not looks_like_answers("see R2 below")


def test_rule_based_answers_ignore_unknown_ids_and_lines_without_examples():
    llm = RuleBasedLLM()
    interp = llm.interpret("T", "## Requirements\n- needs an example\n- also vague here\n")
    out = llm.interpret("T", "", previous=interp, answers="R9: `f(1)` returns `2`\nR1: no example\nr2: `g()` returns `3`")
    assert [r.testable for r in out.requirements] == [False, True]
    assert out.requirements[1].examples == ["`g()` returns `3`"]
    assert [q.split(":")[0] for q in out.open_questions] == ["R1"]


# --------------------------------------------------------------------------- vault and tokens


def test_token_claims_and_expiry_boundaries(monkeypatch):
    tok = issue_token({"vid": 3, "scope": "runner"}, ttl_s=60)
    claims = verify_token(tok)
    assert claims["vid"] == 3 and claims["scope"] == "runner"
    assert int(time.time()) + 55 <= claims["exp"] <= int(time.time()) + 60
    for bad in ("nodot", "a.b", tok + "x", "!!!." + tok.split(".")[1], "é." + tok.split(".")[1]):
        with pytest.raises(VaultError):
            verify_token(bad)
    payload = base64.urlsafe_b64encode(b"not json").rstrip(b"=").decode()
    import hashlib
    import hmac

    from blindcheck.config import get_settings
    sig = base64.urlsafe_b64encode(hmac.new(get_settings().token_secret.encode(), payload.encode(),
                                            hashlib.sha256).digest()).rstrip(b"=").decode()
    with pytest.raises(VaultError, match="malformed"):
        verify_token(f"{payload}.{sig}")


def test_vault_keys_and_tamper_detection(tmp_path):
    assert Vault.key_for("a/b", 7, "h") == "a/b/pr-7/h"
    store = LocalBlobStore(tmp_path / "v")
    vault = Vault(store=store)
    vault.put_suite("k", GeneratedSuite(tests=[]))
    (blob,) = list((tmp_path / "v").iterdir())
    blob.write_bytes(blob.read_bytes()[:-3] + b"xyz")
    with pytest.raises(VaultError, match="integrity"):
        vault.get_suite("k")
    assert store._path("k") != store._path("k2") and store._path("k").suffix == ".bin"


# --------------------------------------------------------------------------- interface helpers


def test_test_path_detection():
    yes = ["tests/x.py", "test/x.py", "pkg/test_x.py", "x_test.py", "conftest.py", "a/tests/b/c.py"]
    no = ["pkg/x.py", "tests.py", "pkg/testing.py", "contest.py", "pkg/attest_x.py"]
    assert all(is_test_path(PurePosixPath(p)) for p in yes)
    assert not any(is_test_path(PurePosixPath(p)) for p in no)


def test_source_iteration_skips_hidden_and_vendored(tmp_path):
    for rel in ["pkg/a.py", ".hidden/b.py", "venv/c.py", "node_modules/d.py", "setup.py", "tests/test_e.py",
                "src/pkg2/f.py", "build/g.py"]:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("def f():\n    pass\n")
    assert sorted(str(r) for _, r in iter_source_files(tmp_path)) == ["pkg/a.py", "src/pkg2/f.py"]


def test_importable_names_prefers_first_definition():
    from blindcheck.interface import extract_from_source
    a = extract_from_source("def f():\n    pass\nclass C:\n    pass\n", "m1")
    b = extract_from_source("def f():\n    pass\n", "m2")
    a.functions += b.functions
    assert importable_names(a) == {"f": "m1", "C": "m1"}


# --------------------------------------------------------------------------- testgen validation


def make_ctx(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "sub").mkdir()
    (tmp_path / "pkg" / "sub" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "sub" / "mod.py").write_text("def f():\n    pass\nclass K:\n    pass\n")
    (tmp_path / "requirements.txt").write_text("Some-Lib\n")
    from blindcheck.interface import extract_interface
    return build_context(tmp_path, extract_interface(tmp_path))


def test_build_context_registers_parent_packages_and_deps(tmp_path):
    ctx = make_ctx(tmp_path)
    assert {"pkg", "pkg.sub", "pkg.sub.mod"} <= ctx.project_modules
    assert ctx.module_names["pkg.sub.mod"] == {"f", "K"} and ctx.third_party == {"some_lib"}


@pytest.mark.parametrize("code,ok", [
    ("from pkg.sub.mod import f, K\nimport os, json\ndef test_R1_a():\n    assert f()\n", True),
    ("from pkg.sub import mod\ndef test_R1_a():\n    assert mod\n", True),
    ("from pkg.sub.mod import *\ndef test_R1_a():\n    assert 1\n", True),
    ("import some_lib.x\ndef test_R1_a():\n    assert 1\n", True),
    ("from __future__ import annotations\nimport pytest\ndef test_R1_a():\n    pytest.raises(ValueError)\n", True),
    ("import pytest\ndef test_R1_a():\n    with pytest.raises(ValueError):\n        int('x')\n", True),
    ("import pytest\ndef test_R1_a():\n    assert 1 == pytest.approx(1)\n", True),
    ("import pytest\ndef test_R1_a():\n    pytest.warns(UserWarning)\n", True),
    ("class TestX:\n    def test_R1_a(self):\n        assert 1\n", True),
    ("async def test_R1_a():\n    assert 1\n", True),
    ("from . import x\ndef test_R1_a():\n    assert 1\n", False),
    ("from pkg.sub.mod import hidden\ndef test_R1_a():\n    assert 1\n", False),
    ("import requests\ndef test_R1_a():\n    assert 1\n", False),
    ("class TestX:\n    def test_other(self):\n        assert 1\n", False),
    ("class Helper:\n    def test_R1_a(self):\n        assert 1\n", False),
    ("import pytest\n@pytest.mark.xfail\ndef test_R1_a():\n    assert 1\n", False),
    ("def test_R1_a():\n    print(1)\n", False),
    ("x = 1\n", False),
])
def test_validator_cases(tmp_path, code, ok):
    ctx = make_ctx(tmp_path)
    problems = validate_test(GeneratedTest(requirement_id="R1", filename="test_bc_R1.py", code=code), ctx, {"R1"})
    assert (problems == []) is ok, problems


def test_validator_rejects_bad_metadata(tmp_path):
    ctx = make_ctx(tmp_path)
    t = GeneratedTest(requirement_id="R9", filename="../evil.py", code="def test_R9_a():\n    assert 1\n")
    problems = validate_test(t, ctx, {"R1"})
    assert any("unknown requirement" in p for p in problems) and any("bad filename" in p for p in problems)


def test_dedupe_filenames():
    tests = [GeneratedTest(requirement_id="R1", filename="test_a.py", code="") for _ in range(3)]
    _dedupe_filenames(tests)
    assert [t.filename for t in tests] == ["test_a.py", "test_a_2.py", "test_a_3.py"]


# --------------------------------------------------------------------------- runner


def test_pythonpath_includes_src_and_existing(tmp_path, monkeypatch):
    (tmp_path / "src").mkdir()
    monkeypatch.setenv("PYTHONPATH", "/existing")
    assert runner._pythonpath(tmp_path).split(os.pathsep) == [str(tmp_path), str(tmp_path / "src"), "/existing"]
    monkeypatch.delenv("PYTHONPATH")
    (tmp_path / "src").rmdir()
    assert runner._pythonpath(tmp_path) == str(tmp_path)


def test_run_pytest_error_paths(tmp_path):
    results, err = runner.run_pytest(tmp_path, ["nothing_here"], timeout_s=60)
    assert results == [] and err and ("no tests" in err or "exit" in err)
    results, err = runner.run_pytest(tmp_path, [], timeout_s=60, python="/definitely/not/python")
    assert results == [] and err


def test_run_pytest_usage_error_is_reported(tmp_path):
    (tmp_path / "test_ok.py").write_text("def test_a():\n    assert 1\n")
    results, err = runner.run_pytest(tmp_path, ["test_ok.py", "--no-such-flag"], timeout_s=60)
    assert results == [] and err and "exit" in err


def test_run_pytest_passes_project_on_path(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "lib.py").write_text("X = 3\n")
    (tmp_path / "test_imp.py").write_text("from lib import X\n\ndef test_R1_a():\n    assert X == 3\n")
    results, err = runner.run_pytest(tmp_path, ["test_imp.py"], timeout_s=60)
    assert err is None and [(r.requirement_id, r.outcome) for r in results] == [("R1", Outcome.PASSED)]


def test_apply_overrides(tmp_path):
    (tmp_path / "keep.py").write_text("old")
    (tmp_path / "gone.py").write_text("x")
    runner.apply_overrides(tmp_path, {"keep.py": "new", "gone.py": None, "missing.py": None,
                                      "deep/dir/f.py": "y", "../escape.py": "no"})
    assert (tmp_path / "keep.py").read_text() == "new" and not (tmp_path / "gone.py").exists()
    assert (tmp_path / "deep/dir/f.py").read_text() == "y" and not (tmp_path.parent / "escape.py").exists()
    runner.apply_overrides(tmp_path, None)


def test_hidden_tests_empty_suite_and_mapping(tmp_path):
    assert runner.run_hidden_tests(tmp_path, GeneratedSuite(tests=[])).results == []
    (tmp_path / "m.py").write_text("def f():\n    return 1\n")
    suite = GeneratedSuite(tests=[GeneratedTest(requirement_id="R7", filename="test_bc_x.py",
                                                code="import nope\n\ndef test_x():\n    assert 1\n")])
    report = runner.run_hidden_tests(tmp_path, suite, 60)
    assert [(r.requirement_id, r.outcome) for r in report.results] == [("R7", Outcome.COULD_NOT_VERIFY)]
    assert report.duration_s > 0 and report.error is None


def test_clean_rerun_edges(tmp_path):
    assert runner.clean_rerun(tmp_path, {}) == ([], None)
    assert runner.clean_rerun(tmp_path, {"../x.py": "y"}) == ([], "nothing to re-run")
    (tmp_path / "m.py").write_text("V = 1\n")
    base = {"tests/test_a.py": "from m import V\n\ndef test_one():\n    assert V == 1\n\ndef test_two():\n    assert V == 2\n"}
    results, err = runner.clean_rerun(tmp_path, base, 60, targets=["tests/test_a.py::test_one", "other.py::x"])
    assert err is None and [(r.nodeid.split("::")[-1], r.outcome) for r in results] == [("test_one", Outcome.PASSED)]
    results, _ = runner.clean_rerun(tmp_path, base, 60, overrides={"conftest.py": "import pytest\n"})
    assert sorted(r.outcome for r in results) == [Outcome.FAILED, Outcome.PASSED]


def test_trim():
    assert runner._trim("  short  ") == "short"
    long = runner._trim("x" * 1000)
    assert len(long) == 600 and long.endswith("...")


# --------------------------------------------------------------------------- dependencies


@pytest.mark.parametrize("a,b,d", [("", "", 0), ("abc", "", 3), ("", "ab", 2), ("abc", "abc", 0),
                                   ("abc", "acb", 1), ("kitten", "sitting", 3), ("ab", "ba", 1),
                                   ("abcd", "badc", 2), ("ca", "abc", 3)])
def test_damerau_levenshtein(a, b, d):
    assert deps.damerau_levenshtein(a, b) == d


def test_near_typo_rules():
    popular = {"requests", "python-dateutil", "numpy", "pandas"}
    assert deps.near_typo("requests", popular) is None
    assert deps.near_typo("reqests", popular) == "requests"
    assert deps.near_typo("pythondateutil", popular) == "python-dateutil"
    assert deps.near_typo("pyhton-dateutil", popular) == "python-dateutil"
    assert deps.near_typo("pandsa", popular) == "pandas"
    assert deps.near_typo("numpyy", popular) == "numpy"
    assert deps.near_typo("nunpyy", popular) is None  # distance 2 on a short name
    assert deps.near_typo("pandas-extra-long-name", popular) is None
    assert deps.near_typo("abcd", popular) is None  # shorter than 5


def test_requirement_line_and_file_detection():
    f = deps._from_requirement_line
    assert f("Foo_Bar.baz>=1  # c") == "foo-bar-baz" and f("   ") is None and f("# only comment") is None
    assert f("-r x.txt") is None and f("git+https://x") is None and f("./pkg") is None and f("@bad") is None
    yes = ["requirements.txt", "deps/requirements-dev.txt", "pyproject.toml", "poetry.lock", "uv.lock",
           "pdm.lock", "Pipfile"]
    no = ["requirements.md", "README.txt", "setup.cfg", "package.json", "Pipfile.lock"]
    assert all(deps.is_dependency_file(p) for p in yes) and not any(deps.is_dependency_file(p) for p in no)


def test_declared_packages_reads_project_files(tmp_path):
    (tmp_path / "requirements-test.txt").write_text("pytest\n")
    (tmp_path / "pyproject.toml").write_text('[project]\ndependencies = ["attrs"]\n')
    (tmp_path / "Pipfile").write_text('[packages]\nrich = "*"\n')
    (tmp_path / "notes.txt").write_text("django\n")
    assert deps.declared_packages(tmp_path) == {"pytest", "attrs", "rich"}


def test_established_thresholds():
    now = datetime.now(UTC)
    info = deps.PackageInfo
    assert deps._established(info(True, now - timedelta(days=400), 100_000))
    assert not deps._established(info(True, now - timedelta(days=400), 99_999))
    assert not deps._established(info(True, now - timedelta(days=300), 10**7))
    assert not deps._established(info(True, None, 10**7))
    assert not deps._established(info(True, now - timedelta(days=400), None))


def test_pypi_client_parsing():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if "pypistats" in request.url.host:
            return httpx.Response(200, json={"data": {"last_month": 42}})
        return httpx.Response(200, json={"releases": {
            "2.0": [{"upload_time_iso_8601": "2024-05-01T00:00:00Z"}],
            "1.0": [{"upload_time_iso_8601": "2023-01-02T00:00:00Z"}, {"no_time": True}], "0.1": []}})

    info = deps.PyPIClient(http=httpx.Client(transport=httpx.MockTransport(handler))).lookup("pkg")
    assert info == deps.PackageInfo(True, datetime(2023, 1, 2, tzinfo=UTC), 42)
    assert seen == ["https://pypi.org/pypi/pkg/json", "https://pypistats.org/api/packages/pkg/recent"]


def test_pypi_client_partial_failures():
    def stats_down(request):
        if "pypistats" in request.url.host:
            return httpx.Response(503)
        return httpx.Response(200, json={"releases": {}})

    info = deps.PyPIClient(http=httpx.Client(transport=httpx.MockTransport(stats_down))).lookup("pkg")
    assert info == deps.PackageInfo(True, None, None)

    def bad_json(request):
        return httpx.Response(200, content=b"not json")

    assert deps.PyPIClient(http=httpx.Client(transport=httpx.MockTransport(bad_json))).lookup("pkg") is None
    client = deps.PyPIClient()
    assert client.http.headers["User-Agent"] == "blindcheck-dependency-check"
    assert client.http.timeout.read == 10.0


def test_lookup_deadline(monkeypatch):
    monkeypatch.setattr(deps, "LOOKUP_DEADLINE_S", 0.2)

    class Slow:
        def lookup(self, name):
            time.sleep(1)
            return deps.PackageInfo(True)

    out = deps.check_dependencies({}, {"requirements.txt": "slow-package\n"}, pypi=Slow())
    assert [f.title for f in out] == ["Could not check `slow-package` on PyPI"]
