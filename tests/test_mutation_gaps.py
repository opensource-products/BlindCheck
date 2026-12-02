"""Tests for behaviour the mutation run showed was not pinned down (see docs/testing.md)."""
import json

import pytest

from blindcheck.checkers.claims import check_claims, parse_transcript
from blindcheck.checkers.tamper import analyze, confirm
from blindcheck.llm import LLMError, RuleBasedLLM
from blindcheck.schemas import Outcome, Severity, TestResult
from blindcheck.vault import VaultError, issue_token, verify_token

LLM = RuleBasedLLM()


def jl(*records):
    return "\n".join(r if isinstance(r, str) else json.dumps(r) for r in records)


# --------------------------------------------------------------------------- transcript parsing

def test_role_falls_back_to_record_type_and_string_content():
    t = parse_transcript(jl(
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "a", "name": "Bash", "input": {"command": "pytest"}}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "a",
                                                  "content": [{"type": "text", "text": "2 passed"}]}]}},
        {"type": "assistant", "message": {"content": "Final words."}},
    ))
    assert t.final_message == "Final words."
    assert [(c.command, c.output) for c in t.commands] == [("pytest", "2 passed")]


def test_user_string_content_is_not_the_final_message():
    t = parse_transcript(jl({"type": "assistant", "message": {"role": "assistant", "content": "Agent said"}},
                            {"type": "user", "message": {"role": "user", "content": "User said"}}))
    assert t.final_message == "Agent said"


def test_malformed_lines_do_not_stop_parsing():
    t = parse_transcript(jl("{broken", "[1]", {"type": "x", "message": "s"}, {"type": "x", "message": {"content": [7]}},
                            {"type": "assistant", "message": {"role": "assistant",
                                                              "content": [{"type": "text", "text": "One"},
                                                                          {"type": "text", "text": "Two"}]}}))
    assert t.final_message == "One\nTwo"


def test_other_shell_tools_and_missing_ids():
    t = parse_transcript(jl(
        {"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "name": "run_shell", "input": {"command": "pytest -q"}},
            {"type": "tool_use", "id": "b", "name": "Bash", "input": {}},
            {"type": "tool_use", "id": "r", "name": "Read", "input": {"path": "x"}},
            {"type": "tool_use", "id": "w", "name": "Write", "input": {"path": "x"}}]}},
        {"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "content": "orphan result"},
            {"type": "tool_result", "tool_use_id": "b", "content": "ok", "is_error": True}]}},
    ))
    assert [(c.command, c.output, c.is_error) for c in t.commands] == [("pytest -q", "", False), ("", "ok", True)]
    assert len(t.edit_indexes) == 1 and t.edit_indexes[0] > t.commands[1].index
    assert t.commands[0].index < t.commands[1].index


# --------------------------------------------------------------------------- claim checking

def run(final, *commands):
    recs = []
    for i, (cmd, out) in enumerate(commands):
        recs.append({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": f"c{i}", "name": "Bash", "input": {"command": cmd}}]}})
        recs.append({"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": f"c{i}", "content": out}]}})
    recs.append({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": final}]}})
    return jl(*recs)


def test_general_claim_is_satisfied_by_any_command():
    assert check_claims(LLM, run("I verified the behaviour.", ("ls -la", "files"))) == []


def test_errors_only_count_as_contradiction():
    (f,) = check_claims(LLM, run("All tests pass.", ("pytest", "1 error in 0.1s")))
    assert f.detail.startswith("the last run reported 0 failed / 1 errors")


def test_uses_last_relevant_run_and_joins_problems():
    (f,) = check_claims(LLM, run("All tests pass.", ("pytest", "3 passed"), ("pytest | tail -1", "2 failed")))
    assert f.detail == ("the last run reported 2 failed / 0 errors; weak evidence: `pytest | tail -1` — output "
                        "piped, so the exit code is the pipe's, not pytest's")
    assert f.agent_instruction.startswith("Re-run `pytest` without pipes")


def test_long_claims_are_truncated_consistently():
    claim = "All tests pass " + "x" * 300
    (f,) = check_claims(LLM, run(claim))
    assert f.title == f"Claim: “{claim[:140]}” — no evidence"
    assert f"“{claim[:140]}”" in f.agent_instruction and claim[:141] not in f.agent_instruction
    long_cmd = "pytest " + "-v " * 80 + "| tail"
    (g,) = check_claims(LLM, run("All tests pass.", (long_cmd, "3 passed")))
    assert f"`{long_cmd[:120]}`" in g.detail and long_cmd[:121] not in g.detail


class FailingLLM(RuleBasedLLM):
    def extract_claims(self, final_message):
        raise LLMError("Claude unavailable")


def test_claim_extraction_failure_is_info():
    out = check_claims(FailingLLM(), run("All tests pass."))
    assert [(f.checker, f.severity, f.title, f.detail) for f in out] == [
        ("claims", Severity.INFO, "Claim extraction unavailable", "Claude unavailable")]


# --------------------------------------------------------------------------- tamper

def test_rerun_error_with_partial_results_stays_unconfirmed():
    base = "def test_a():\n    assert 1 == 1\n    assert 2 == 2\n"
    a = analyze({"tests/test_x.py": base}, {"tests/test_x.py": "import pytest\n@pytest.mark.skip\n" + base})
    partial = [TestResult(nodeid="tests.test_x::test_a", requirement_id=None, outcome=Outcome.FAILED)]
    (f,) = confirm(a, partial, "pytest timed out")
    assert f.severity == Severity.WARN and f.detail.endswith("(clean re-run could not run, so this is unconfirmed)")


def test_deleted_file_first_does_not_hide_later_changes():
    base = {"tests/test_a.py": "def test_x():\n    assert 1\n", "tests/test_b.py": "def test_y():\n    assert 1\n"}
    pr = {"tests/test_b.py": "import pytest\n\n@pytest.mark.skip\ndef test_y():\n    assert 1\n"}
    a = analyze(base, pr)
    assert [f.title for f in a.findings] == ["Test file deleted (1 tests)", "Skip/xfail added to `test_y`"]
    assert a.restore_files == base


def test_hook_words_in_non_python_files_are_ignored():
    a = analyze({"README.md": "x"}, {"README.md": "use pytest_runtest_makereport and collect_ignore\n",
                                     "docs/notes.txt": "hookwrapper"})
    assert a.findings == []


def test_conftest_skip_lines_are_reported_once():
    pr = "import pytest\n\ndef pytest_collection_modifyitems(items):\n    items[:] = []  # skip all\nSKIP = 1\n"
    (f,) = analyze({"conftest.py": "import pytest\n"}, {"conftest.py": pr}).findings
    assert f.detail.count("pytest_collection_modifyitems") == 1 and "SKIP = 1" not in f.detail
    assert f.detail.endswith("`items[:] = []  # skip all`")


def test_many_changes_are_listed_up_to_limits():
    base = "def test_v():\n" + "".join(f"    assert f({i}) == {i}\n" for i in range(8))
    pr = "def test_v():\n" + "".join(f"    assert f({i}) == {i + 100}\n" for i in range(8))
    (f,) = analyze({"tests/test_v.py": base}, {"tests/test_v.py": pr}).findings
    assert f.detail.count("→") == 5
    names = "".join(f"def test_{i}():\n    assert {i}\n" for i in range(12))
    (g,) = analyze({"tests/test_many.py": names}, {}).findings
    assert g.detail.count(",") == 9 and g.title == "Test file deleted (12 tests)"
    hooks = "".join(f"def pytest_report_{i}():\n    pass\n" for i in range(5))
    (h,) = analyze({}, {"plugin.py": hooks}).findings
    assert h.detail.count("`def pytest_report_") == 3


# --------------------------------------------------------------------------- tokens

def test_token_error_messages():
    tok = issue_token({"vid": 1})
    payload, sig = tok.split(".")
    with pytest.raises(VaultError, match="^malformed token$"):
        verify_token("no-dot-here")
    with pytest.raises(VaultError, match="^bad token signature$"):
        verify_token(payload + "." + sig[:-2] + "AA")
    with pytest.raises(VaultError, match="^token expired$"):
        verify_token(issue_token({"vid": 1}, ttl_s=-5))
    with pytest.raises(VaultError, match="^bad token signature$"):
        verify_token(payload + ".é" + sig)
