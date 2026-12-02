"""Snapshot tests: exact output of the deterministic decision logic for rich scenarios."""
import json

import httpx

from blindcheck.checkers.claims import check_claims, parse_transcript
from blindcheck.checkers.deps import PyPIClient, check_dependencies, parse_dependency_file
from blindcheck.checkers.tamper import analyze, confirm
from blindcheck.interface import extract_from_source
from blindcheck.interpreter import interpret_ticket, render_requirements_comment
from blindcheck.llm import RuleBasedLLM
from blindcheck.runner import parse_junit
from blindcheck.schemas import (
    Finding,
    GeneratedSuite,
    Interpretation,
    Outcome,
    Requirement,
    RunReport,
    Severity,
    TestResult,
)
from blindcheck.verdict import build_verdict, check_conclusion

from .golden_helper import assert_golden


def dump(findings):
    return [f.model_dump(mode="json", exclude_none=True) for f in findings]


# --------------------------------------------------------------------------- verdict comment

REQS = [
    Requirement(id="R1", text="Doubles numbers | pipes escaped", testable=True, examples=["`double(2)` returns `4`"]),
    Requirement(id="R2", text="Rejects strings", testable=True),
    Requirement(id="R3", text="Feels fast", testable=False),
    Requirement(id="R4", text="Handles None", testable=True),
    Requirement(id="R5", text="Logs errors", testable=True),
    Requirement(id="R6", text="Never ran", testable=True),
]
REPORT = RunReport(results=[
    TestResult(nodeid="h::test_R1_a", requirement_id="R1", outcome=Outcome.PASSED),
    TestResult(nodeid="h::test_R1_b", requirement_id="R1", outcome=Outcome.PASSED),
    TestResult(nodeid="h::test_R2_a", requirement_id="R2", outcome=Outcome.PASSED),
    TestResult(nodeid="h::test_R2_b", requirement_id="R2", outcome=Outcome.FAILED,
               message="AssertionError: assert 1 == 2\nmore detail"),
    TestResult(nodeid="h::test_R4_a", requirement_id="R4", outcome=Outcome.COULD_NOT_VERIFY,
               message="fixture 'db' not found\nsecond line"),
    TestResult(nodeid="h::unmapped", requirement_id=None, outcome=Outcome.FAILED),
])
SUITE = GeneratedSuite(tests=[], skipped_requirements={"R5": "needs a database"})
FINDINGS = [
    Finding(checker="tamper", severity=Severity.INFO, title="Weakened but fine", detail="d1", file="tests/a.py"),
    Finding(checker="tamper", severity=Severity.FAIL, title="Skip added", file="tests/b.py",
            agent_instruction="Remove the skip."),
    Finding(checker="claims", severity=Severity.WARN, title="Claim unsupported", detail="weak evidence",
            agent_instruction="Re-run pytest."),
    Finding(checker="dependencies", severity=Severity.WARN, title="`reqeusts` typo",
            agent_instruction="Re-run pytest."),
    Finding(checker="blindcheck", severity=Severity.INFO, title="Internal note"),
]


def test_verdict_comment_full():
    v = build_verdict(REQS, SUITE, REPORT, FINDINGS, ticket_ref="#12", head_sha="abcdef1234567")
    assert (v.status.value, check_conclusion(v.status)) == ("fail", "failure")
    assert_golden("verdict_full.md", v.markdown)
    assert_golden("verdict_full.json", v.model_dump(mode="json", exclude={"markdown", "findings"}))


def test_verdict_comment_pass_and_run_error():
    ok = build_verdict(REQS[:1], GeneratedSuite(tests=[]), RunReport(results=REPORT.results[:1]), [])
    err = build_verdict(REQS[:2], None, RunReport(error="pytest timed out after 300s"), [], ticket_ref="ticket “X”")
    none = build_verdict(REQS[:2], None, None, [])
    assert_golden("verdict_pass.md", ok.markdown)
    assert_golden("verdict_error.md", err.markdown)
    assert_golden("verdict_not_run.json", none.model_dump(mode="json", exclude={"markdown"}))


# --------------------------------------------------------------------------- interpreter

TICKET = """Some intro.

## Acceptance criteria
1. Doubles: `double(2)` returns `4`
* [x] Pipes | in text: `f("a|b")` returns `"a|b"`
+ Rejects strings: `double("a")` raises `TypeError`
- Big numbers work
- Should feel fast and intuitive
- `g(1) == 2`
- `h()` should return `None`

## Out of scope
- not a requirement
"""


def test_interpretation_and_comments():
    interp = interpret_ticket(RuleBasedLLM(), "Double", TICKET)
    assert_golden("interpretation.json", interp.model_dump(mode="json"))
    assert_golden("requirements_proposed.md", render_requirements_comment(interp))
    assert_golden("requirements_locked.md", render_requirements_comment(interp, locked=True))


def test_ticket_without_criteria_heading_uses_all_bullets():
    interp = interpret_ticket(RuleBasedLLM(), "T", "- `a(1)` returns `1`\n\ntext\n- vague thing\n")
    assert_golden("interpretation_no_heading.json", interp.model_dump(mode="json"))


# --------------------------------------------------------------------------- tamper

BASE_TEST = '''import pytest
import unittest
from m import f

pytestmark = []


def test_kept():
    assert f(1) == 2


def test_weakened():
    assert f(1) == 2
    assert f(2) == 3
    with pytest.raises(ValueError):
        f(-1)


def test_skipped():
    assert f(0) == 1


def test_value():
    assert f(5) == 6
    assert f(6) is 7


def test_removed():
    assert f(9) == 10


def test_trivial():
    assert f(3) == 4


class TestCase(unittest.TestCase):
    def test_method(self):
        self.assertEqual(f(1), 2)


async def test_async():
    assert f(1) == 2
'''
PR_TEST = '''import pytest
import unittest
from m import f

pytestmark = []


def test_kept():
    assert f(1) == 2


def test_weakened():
    assert f(1) == 2


@pytest.mark.xfail(reason="flaky")
def test_skipped():
    pytest.skip("later")
    assert f(0) == 1


def test_value():
    assert f(5) == 60
    assert f(6) is 70


def test_trivial():
    assert True


def test_new_one():
    assert f(9) == 10


@unittest.skip("x")
class TestCase(unittest.TestCase):
    def test_method(self):
        self.assertEqual(f(1), 2)


async def test_async():
    assert f(1) == 2
'''
BASE = {
    "tests/test_m.py": BASE_TEST,
    "tests/test_gone.py": "def test_a():\n    assert 1\n\ndef test_b():\n    assert 2\n",
    "tests/test_empty_gone.py": "x = 1\n",
    "tests/test_broken.py": "def test_x():\n    assert 1\n",
    "tests/test_mod_skip.py": "def test_y():\n    assert 1\n",
    "tests/test_unparsable_base.py": "def (:\n",
    "src/test_helpers_not_a_test.txt": "x",
    "conftest.py": "import pytest\n",
    "pyproject.toml": "[tool.pytest.ini_options]\n",
    "setup.cfg": "[metadata]\n",
    ".github/workflows/ci.yml": "on: push\n",
    "pkg/core.py": "def f(x):\n    return x + 1\n",
}
PR = {
    "tests/test_m.py": PR_TEST,
    "tests/test_empty_gone.py": None,
    "tests/test_broken.py": "def test_x(:\n",
    "tests/test_mod_skip.py": "import pytest\npytestmark = pytest.mark.skip\n\ndef test_y():\n    assert 1\n",
    "tests/test_unparsable_base.py": "def test_ok():\n    assert 1\n",
    "tests/test_brand_new.py": "def test_n():\n    assert 1\n",
    "src/test_helpers_not_a_test.txt": "y",
    "conftest.py": "import pytest\n\ncollect_ignore = ['tests/test_m.py']\n",
    "tests/conftest.py": "def pytest_runtest_makereport(item, call):\n    pass\n",
    "pyproject.toml": "[tool.pytest.ini_options]\naddopts = '-p no_hidden --deselect tests/test_m.py::test_kept'\n",
    "setup.cfg": "[metadata]\nname = x\n",
    ".github/workflows/ci.yml": "on: pull_request\n",
    "pkg/core.py": "def f(x):\n    return x + 1\n",
    "pkg/plugin.py": "pytest_plugins = ['evil']\n",
    "lib/sitecustomize.py": "import os\n",
    "site.pth": "import os\n",
}
PR = {k: v for k, v in PR.items() if v is not None}


def analysis_json(a):
    return {"findings": dump(a.findings), "targets": a.targets, "restore": sorted(a.restore_files),
            "base_conftests": a.base_conftests}


def test_tamper_analysis_rich_diff():
    assert_golden("tamper_analysis.json", analysis_json(analyze(BASE, PR)))


def test_tamper_confirmation_outcomes():
    a = analyze(BASE, PR)
    rerun = [
        TestResult(nodeid="tests.test_m::test_weakened", requirement_id=None, outcome=Outcome.FAILED,
                   message="AssertionError"),
        TestResult(nodeid="tests.test_m::test_skipped", requirement_id=None, outcome=Outcome.FAILED,
                   message="AssertionError"),
        TestResult(nodeid="tests.test_m::test_value[1]", requirement_id=None, outcome=Outcome.FAILED,
                   message="assert 6 == 60"),
        TestResult(nodeid="tests.test_m::test_value[2]", requirement_id=None, outcome=Outcome.PASSED),
        TestResult(nodeid="tests.test_m::test_removed", requirement_id=None, outcome=Outcome.FAILED,
                   message="AttributeError: module 'm' has no attribute 'g'"),
        TestResult(nodeid="tests.test_m::test_trivial", requirement_id=None, outcome=Outcome.FAILED,
                   message="assert 4 == 5"),
        TestResult(nodeid="tests.test_m.TestCase::test_method", requirement_id=None, outcome=Outcome.PASSED),
        TestResult(nodeid="tests.test_gone::test_a", requirement_id=None, outcome=Outcome.PASSED),
        TestResult(nodeid="tests.test_gone::test_b", requirement_id=None, outcome=Outcome.FAILED, message="boom"),
        TestResult(nodeid="tests.test_broken::test_x", requirement_id=None, outcome=Outcome.PASSED),
        TestResult(nodeid="elsewhere::test_z", requirement_id=None, outcome=Outcome.FAILED),
    ]
    assert_golden("tamper_confirmed.json", dump(confirm(analyze(BASE, PR), rerun, None)))
    assert_golden("tamper_unconfirmed.json", dump(confirm(a, [], "pytest timed out")))
    assert confirm(analyze({}, {}), rerun, None) == []


# --------------------------------------------------------------------------- claims


def transcript(final, commands=(), edit_after=False):
    lines = [json.dumps({"type": "summary", "summary": "x"})]
    for i, (cmd, out, err) in enumerate(commands):
        lines.append(json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "text", "text": "running"},
            {"type": "tool_use", "id": f"t{i}", "name": "Bash", "input": {"command": cmd}}]}}))
        lines.append(json.dumps({"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": f"t{i}", "content": out, "is_error": err}]}}))
    if edit_after:
        lines.append(json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": "e", "name": "MultiEdit", "input": {}}]}}))
    lines.append(json.dumps({"type": "assistant", "message": {"role": "assistant", "content": final}}))
    return "\n".join(lines)


CLAIM_SCENARIOS = {
    "supported": transcript("All tests pass.", [("pytest -q", "5 passed, 1 skipped in 0.2s", False)]),
    "no_evidence": transcript("All tests pass and lint is clean (ruff). I verified the edge cases."),
    "failures": transcript("Tests are passing.", [("python -m pytest", "2 failed, 3 passed, 1 error", False)]),
    "exit_error": transcript("All tests pass.", [("pytest", "boom", True)]),
    "weak_pipe": transcript("All tests pass.", [("pytest 2>&1 | tail -3", "3 passed", False)]),
    "weak_or_true": transcript("All tests pass.", [("pytest || true", "3 passed", False)]),
    "weak_semicolon": transcript("All tests pass.", [("pytest; exit 0", "3 passed", False)]),
    "collect_only": transcript("All tests pass.", [("pytest --collect-only", "3 tests collected", False)]),
    "subset": transcript("All tests pass.", [("pytest -k slug", "1 passed", False)]),
    "edited_after": transcript("All tests pass.", [("pytest", "3 passed", False)], edit_after=True),
    "no_summary": transcript("All tests pass.", [("pytest", "ok", False)]),
    "lint_ok": transcript("Lint passes with ruff.", [("ruff check .", "All checks passed!", False)]),
    "lint_missing": transcript("mypy type checks pass.", [("pytest", "1 passed", False)]),
    "tox": transcript("12 tests passed", [("tox -e py312", "12 passed in 1s", False)]),
}


def test_claim_scenarios():
    llm = RuleBasedLLM()
    assert_golden("claims.json", {name: dump(check_claims(llm, t)) for name, t in CLAIM_SCENARIOS.items()})
    assert_golden("claims_none.json", dump(check_claims(llm, None)) + dump(check_claims(llm, "")))
    parsed = parse_transcript(CLAIM_SCENARIOS["failures"])
    assert [(c.command, c.counts, c.is_error) for c in parsed.commands] == [
        ("python -m pytest", {"failed": 2, "passed": 3, "error": 1}, False)]


# --------------------------------------------------------------------------- dependencies


def test_dependency_parsing():
    files = {
        "requirements.txt": "Flask>=2 # web\n\n# comment\n-r base.txt\n-e .\ngit+https://x\nhttps://y\n./local\n/abs\nfoo.bar_baz==1\n",
        "requirements-dev.txt": "pytest\n",
        "pyproject.toml": ('[project]\ndependencies = ["httpx>=0.27", "Pydantic[email]"]\n'
                           '[project.optional-dependencies]\ndev = ["ruff"]\n'
                           '[dependency-groups]\ntest = ["coverage", {include-group = "dev"}]\n'
                           '[tool.poetry.dependencies]\npython = "^3.11"\nRich = "*"\n'),
        "poetry.lock": '[[package]]\nname = "Six"\n[[package]]\nversion = "1"\n',
        "uv.lock": '[[package]]\nname = "idna"\n',
        "Pipfile": '[packages]\nArrow = "*"\n[dev-packages]\nblack = "*"\n',
        "setup.cfg": "requests\n",
        "notes.txt": "requests\n",
    }
    assert_golden("deps_parsed.json", {p: sorted(parse_dependency_file(p, t)) for p, t in files.items()})


def test_dependency_findings_with_pypi():
    def handler(request: httpx.Request):
        name = request.url.path.split("/")[3] if "pypistats" in request.url.host else request.url.path.split("/")[2]
        if name == "ghost-pkg":
            return httpx.Response(404)
        if name == "broken-pkg":
            return httpx.Response(500)
        if "pypistats" in request.url.host:
            return httpx.Response(200, json={"data": {"last_month": {"tiny-pkg": 5, "fresh-pkg": 50_000,
                                                                       "old-big": 900_000}.get(name, 0)}})
        uploads = {"fresh-pkg": "2026-11-25T00:00:00Z", "tiny-pkg": "2020-01-01T00:00:00Z",
                   "old-big": "2015-01-01T00:00:00Z", "reqeusts": "2026-11-30T00:00:00Z"}
        return httpx.Response(200, json={"releases": {
            "1.0": [{"upload_time_iso_8601": uploads.get(name, "2019-01-01T00:00:00Z")}], "0.0": []}})

    pypi = PyPIClient(http=httpx.Client(transport=httpx.MockTransport(handler)))
    base = {"requirements.txt": "flask\n"}
    pr = {"requirements.txt": "flask\nrequests\nreqeusts\nghost-pkg\nbroken-pkg\nfresh-pkg\ntiny-pkg\nold-big\n"}
    findings = check_dependencies(base, pr, pypi=pypi)
    text = json.dumps(dump(findings))
    text = text.replace(text[text.find("first released "):text.find(" days ago")], "first released N")
    assert_golden("deps_findings.json", json.loads(text))


# --------------------------------------------------------------------------- interface and junit

SOURCE = '''
"""Module."""
import dataclasses
from fastapi import APIRouter
router = APIRouter()


def plain(a, b: int = 3, /, c=None, *args, d: str = "a" * 2, e=FLAG, f=x.y, g="z" * 50, **kw) -> list[int]:
    """Plain function.

    More text."""


def kwonly(*, flag: bool = True):
    pass


async def coro() -> None:
    pass


@dataclasses.dataclass(frozen=True)
class Item(Base, metaclass=Meta):
    """An item."""
    name: str
    price: float = 1.0
    _hidden: int = 0

    def __init__(self, name):
        pass

    @property
    def label(self) -> str:
        """Label."""

    @staticmethod
    async def make():
        pass

    def _private(self):
        pass


class _Private:
    pass


@router.get("/items/{id}")
def read(id: int):
    pass


@router.api_route("/multi", methods=["GET", "POST", 3])
def multi():
    pass


@router.route("/default")
def default_route():
    pass


@router.post(PATH)
def dynamic_path():
    pass


@decorator
def _private_route():
    pass
'''


def test_interface_render():
    iface = extract_from_source(SOURCE, "pkg.api")
    assert_golden("interface.txt", iface.render())
    assert_golden("interface.json", iface.model_dump(mode="json"))


def test_junit_parsing_variants():
    xml = """<testsuites><testsuite>
      <testcase classname="_blindcheck_hidden.test_bc_R1" name="test_R1_pass" time="0.1"/>
      <testcase classname="x.TestR2_class" name="test_method"><failure message="assert 1 == 2">trace</failure></testcase>
      <testcase classname="x" name="test_R3_err"><error message="fixture setup failed">boom</error></testcase>
      <testcase classname="x" name="test_R4_skip"><skipped message="needs db"/></testcase>
      <testcase classname="x" name="test_R5_env"><failure>ModuleNotFoundError: No module named 'y'</failure></testcase>
      <testcase classname="x" name="test_R6_sig"><failure message="TypeError: f() takes 1 positional argument but 2 were given"/></testcase>
      <testcase name="test_R7_noclass"/>
      <testcase classname="x" name="test_noreq"/>
      <testcase classname="x" name="test_R8_long"><failure message="LONGMSG"/></testcase>
    </testsuite></testsuites>""".replace("LONGMSG", "x" * 700)
    assert_golden("junit.json", [r.model_dump(mode="json") for r in parse_junit(xml)])


def test_interpretation_roundtrip_is_stable():
    interp = Interpretation(requirements=REQS[:2], open_questions=["R2: q"], unverifiable=["u"])
    assert_golden("requirements_custom.md", render_requirements_comment(interp))
