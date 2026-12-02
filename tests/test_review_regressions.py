"""Regression tests for the independent code review findings."""
import json
from pathlib import Path

import anthropic
import httpx2
import pytest

from blindcheck.checkers.claims import check_claims, parse_transcript
from blindcheck.checkers.deps import near_typo, popular_packages
from blindcheck.checkers.tamper import analyze, confirm
from blindcheck.llm import AnthropicLLM, LLMError, RuleBasedLLM
from blindcheck.runner import run_hidden_tests
from blindcheck.schemas import (
    GeneratedSuite,
    GeneratedTest,
    Outcome,
    PublicInterface,
    Requirement,
    Severity,
    Status,
    TestResult,
)
from blindcheck.verdict import build_verdict

# --------------------------------------------------------------- Anthropic SDK, real client + mock transport

def sdk_client(*replies):
    """replies: (stop_reason, text) per request, in order."""
    queue = list(replies)
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(body)
        stop, text = queue.pop(0)
        return httpx2.Response(200, json={
            "id": "msg", "type": "message", "role": "assistant", "model": body["model"],
            "content": [{"type": "text", "text": text}], "stop_reason": stop, "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1}})

    client = anthropic.Anthropic(api_key="test", http_client=httpx2.Client(transport=httpx2.MockTransport(handler)))
    return client, seen


SUITE_JSON = json.dumps({"tests": [{"requirement_id": "R1", "filename": "test_bc_R1.py",
                                    "code": "def test_R1_a():\n    assert True\n"}],
                         "skipped": [{"requirement_id": "R2", "reason": "needs a database"}]})


def test_real_sdk_generate_tests_and_skip_reasons():
    client, seen = sdk_client(("end_turn", SUITE_JSON))
    suite = AnthropicLLM(client=client).generate_tests(
        [Requirement(id="R1", text="x", testable=True)], PublicInterface())
    assert suite.tests[0].requirement_id == "R1"
    assert suite.skipped_requirements == {"R2": "needs a database"}
    assert seen[0]["max_tokens"] <= 16000 and seen[0]["model"] == "claude-opus-5-5"


def test_real_sdk_refusal_falls_back_then_raises_llmerror():
    client, seen = sdk_client(("refusal", "I can't help with that"), ("end_turn", SUITE_JSON))
    suite = AnthropicLLM(client=client).generate_tests([Requirement(id="R1", text="x", testable=True)],
                                                       PublicInterface())
    assert len(suite.tests) == 1 and [b["model"] for b in seen] == ["claude-opus-5-5", "claude-opus-4-8"]

    client, _ = sdk_client(("refusal", "no"), ("max_tokens", '{"claims": ['))
    with pytest.raises(LLMError):
        AnthropicLLM(client=client).extract_claims("All tests pass")


# --------------------------------------------------------------- tamper: per-test confirmation

BASE = '''from shop import price


def test_discount():
    assert price(100) == 90


def test_old_helper():
    assert price(0) == 0
'''


def test_requested_expected_change_does_not_taint_other_findings():
    pr = BASE.replace("== 90", "== 80").replace("test_old_helper", "test_zero_price")
    a = analyze({"tests/test_shop.py": BASE}, {"tests/test_shop.py": pr})
    assert sorted(a.targets) == ["tests/test_shop.py::test_discount", "tests/test_shop.py::test_old_helper"]
    rerun = [TestResult(nodeid="tests.test_shop::test_discount", requirement_id=None, outcome=Outcome.FAILED),
             TestResult(nodeid="tests.test_shop::test_old_helper", requirement_id=None, outcome=Outcome.PASSED)]
    out = {f.title: f.severity for f in confirm(a, rerun, None)}
    assert out == {"Expected values changed in `test_discount`": Severity.WARN,
                   "Test removed: `test_old_helper`": Severity.INFO}


def test_class_tests_and_parametrize_ids_match():
    base = "class TestX:\n    def test_a(self):\n        assert 1 == 1\n        assert 2 == 2\n"
    pr = "class TestX:\n    def test_a(self):\n        assert 1 == 1\n"
    a = analyze({"t/test_x.py": base}, {"t/test_x.py": pr})
    assert a.targets == ["t/test_x.py::TestX::test_a"]
    rerun = [TestResult(nodeid="t.test_x.TestX::test_a[1]", requirement_id=None, outcome=Outcome.FAILED)]
    assert confirm(a, rerun, None)[0].severity == Severity.FAIL


# --------------------------------------------------------------- runner: project config, async, signatures

def test_hidden_tests_use_project_conftest_and_async_is_could_not_verify(tmp_path: Path):
    (tmp_path / "m.py").write_text("async def fetch(x):\n    return x\n\ndef f(a):\n    return a\n")
    (tmp_path / "conftest.py").write_text("import pytest\n\n@pytest.fixture\ndef answer():\n    return 42\n")
    suite = GeneratedSuite(tests=[
        GeneratedTest(requirement_id="R1", filename="test_bc_R1.py",
                      code="def test_R1_fixture(answer):\n    assert answer == 42\n"),
        GeneratedTest(requirement_id="R2", filename="test_bc_R2.py",
                      code="from m import fetch\n\nasync def test_R2_async():\n    assert await fetch(1) == 1\n"),
        GeneratedTest(requirement_id="R3", filename="test_bc_R3.py",
                      code="from m import f\n\ndef test_R3_sig():\n    assert f(1, 2) == 1\n"),
    ])
    by_req = {r.requirement_id: r.outcome for r in run_hidden_tests(tmp_path, suite, 60).results}
    assert by_req["R1"] == Outcome.PASSED, "project conftest fixtures are available"
    assert by_req["R2"] in (Outcome.COULD_NOT_VERIFY, Outcome.PASSED)  # never FAILED
    assert by_req["R3"] == Outcome.COULD_NOT_VERIFY, "wrong-signature call is a test bug"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["conftest.py", "m.py"], "checkout untouched"


# --------------------------------------------------------------- claims: hostile transcripts

def test_malformed_transcript_lines_never_crash():
    lines = ["[1, 2]", '"just a string"', '{"message": "x"}', '{"message": {"content": [1, null]}}',
             json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [
                 {"type": "tool_use", "id": 5, "name": "Bash", "input": "pytest"}]}}),
             json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [
                 {"type": "text", "text": "All tests pass."}]}})]
    jsonl = "\n".join(lines)
    assert parse_transcript(jsonl).final_message == "All tests pass."
    assert check_claims(RuleBasedLLM(), jsonl)[0].severity == Severity.WARN


# --------------------------------------------------------------- verdict and deps edge cases

def test_no_requirements_is_never_green():
    assert build_verdict([], GeneratedSuite(tests=[]), None, []).status == Status.COULD_NOT_VERIFY


def test_short_names_are_not_typosquats():
    popular = popular_packages()
    assert near_typo("arq", popular) is None and near_typo("yq", popular) is None
    assert near_typo("reqeusts", popular) == "requests"
