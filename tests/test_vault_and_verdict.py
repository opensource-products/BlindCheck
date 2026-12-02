
import pytest

from blindcheck.schemas import (
    Finding,
    GeneratedSuite,
    GeneratedTest,
    Outcome,
    Requirement,
    RunReport,
    Severity,
    Status,
    TestResult,
)
from blindcheck.vault import LocalBlobStore, Vault, VaultError, issue_token, verify_token
from blindcheck.verdict import agent_block, build_verdict, check_conclusion


def test_vault_roundtrip_is_encrypted(tmp_path):
    store = LocalBlobStore(tmp_path)
    vault = Vault(store=store)
    suite = GeneratedSuite(tests=[GeneratedTest(requirement_id="R1", filename="test_bc_R1.py",
                                                code="SECRET_TEST_BODY = 1")])
    vault.put_suite("acme/app/pr-1/abc", suite)
    raw = b"".join(p.read_bytes() for p in tmp_path.iterdir())
    assert b"SECRET_TEST_BODY" not in raw
    assert vault.get_suite("acme/app/pr-1/abc") == suite
    vault.delete("acme/app/pr-1/abc")
    with pytest.raises(VaultError):
        vault.get_suite("acme/app/pr-1/abc")


def test_tokens_expire_and_resist_tampering():
    tok = issue_token({"vid": 1, "scope": "runner"})
    assert verify_token(tok)["vid"] == 1
    payload, sig = tok.split(".")
    with pytest.raises(VaultError):
        verify_token(payload + "x." + sig)
    expired = issue_token({"vid": 1}, ttl_s=-1)
    with pytest.raises(VaultError):
        verify_token(expired)


REQS = [Requirement(id="R1", text="a", testable=True), Requirement(id="R2", text="b", testable=True),
        Requirement(id="R3", text="c", testable=False)]


def report(*outcomes):
    return RunReport(results=[TestResult(nodeid=f"t::test_R{i}_x", requirement_id=f"R{i}", outcome=o)
                              for i, o in enumerate(outcomes, 1)])


def test_verdict_statuses():
    suite = GeneratedSuite(tests=[])
    v = build_verdict(REQS[:2], suite, report(Outcome.PASSED, Outcome.PASSED), [])
    assert v.status == Status.PASS and check_conclusion(v.status) == "success"
    v = build_verdict(REQS[:2], suite, report(Outcome.PASSED, Outcome.FAILED), [])
    assert v.status == Status.FAIL and check_conclusion(v.status) == "failure"
    v = build_verdict(REQS, suite, report(Outcome.PASSED, Outcome.PASSED), [])
    assert v.status == Status.WARN  # R3 could not be verified
    v = build_verdict(REQS[:2], suite, report(Outcome.COULD_NOT_VERIFY, Outcome.COULD_NOT_VERIFY), [])
    assert v.status == Status.COULD_NOT_VERIFY and check_conclusion(v.status) == "neutral"
    v = build_verdict(REQS[:2], suite, RunReport(error="pytest timed out"), [])
    assert v.status == Status.COULD_NOT_VERIFY
    warn = Finding(checker="claims", severity=Severity.WARN, title="x", agent_instruction="run the tests")
    v = build_verdict(REQS[:2], suite, report(Outcome.PASSED, Outcome.PASSED), [warn])
    assert v.status == Status.WARN and "run the tests" in agent_block(v)


def test_markdown_has_table_and_agent_block():
    v = build_verdict(REQS[:2], GeneratedSuite(tests=[]), report(Outcome.PASSED, Outcome.FAILED), [], "#12")
    assert "<!-- blindcheck:verdict -->" in v.markdown
    assert "| ❌ | R2 |" in v.markdown and "Copy for agent" in v.markdown and "#12" in v.markdown
