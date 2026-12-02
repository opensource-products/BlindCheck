import json

from blindcheck.checkers.claims import check_claims, parse_transcript
from blindcheck.llm import RuleBasedLLM
from blindcheck.schemas import Severity


def tr(final, commands=(), edit_after=False):
    lines = []
    for i, (cmd, out, err) in enumerate(commands):
        lines.append({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": f"t{i}", "name": "Bash", "input": {"command": cmd}}]}})
        lines.append({"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": f"t{i}", "content": [{"type": "text", "text": out}],
             "is_error": err}]}})
    if edit_after:
        lines.append({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": "e", "name": "Edit", "input": {}}]}})
    lines.append({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": final}]}})
    return "\n".join(json.dumps(x) for x in lines) + "\nnot json\n"


LLM = RuleBasedLLM()


def titles(findings):
    return [f.title for f in findings]


def test_supported_claim_has_no_finding():
    assert check_claims(LLM, tr("All tests pass.", [("pytest -q", "3 passed in 0.1s", False)])) == []


def test_no_evidence():
    out = check_claims(LLM, tr("All tests pass."))
    assert out and "no evidence" in out[0].title and out[0].severity == Severity.WARN


def test_weak_evidence_pipe_and_or_true():
    for cmd in ("pytest | tail -5", "pytest || true", "pytest --collect-only"):
        out = check_claims(LLM, tr("All tests pass.", [(cmd, "3 passed", False)]))
        assert out and "weak evidence" in out[0].detail, cmd


def test_contradicted_and_edited_after():
    out = check_claims(LLM, tr("Tests are passing.", [("pytest", "1 failed, 2 passed", True)]))
    assert "1 failed" in out[0].detail
    out = check_claims(LLM, tr("All tests pass.", [("pytest", "2 passed", False)], edit_after=True))
    assert "edited after" in out[0].detail


def test_lint_claims_and_missing_transcript():
    out = check_claims(LLM, tr("Lint passes with ruff.", [("pytest", "1 passed", False)]))
    assert out and "no evidence" in out[0].title
    info = check_claims(LLM, None)
    assert info[0].severity == Severity.INFO


def test_parse_transcript_final_message():
    t = parse_transcript(tr("Done!", [("pytest", "1 passed", False)]))
    assert t.final_message == "Done!" and t.commands[0].counts == {"passed": 1}
