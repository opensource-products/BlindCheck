"""Steps 25-26: combine everything into one PR comment and a pass / warn / fail check.

Principle: when unsure, say "could not verify", never "fail".
"""

from __future__ import annotations

from .schemas import (
    Finding,
    GeneratedSuite,
    Outcome,
    Requirement,
    RequirementVerdict,
    RunReport,
    Severity,
    Status,
    Verdict,
)

VERDICT_MARKER = "<!-- blindcheck:verdict -->"
ICON = {Status.PASS: "✅", Status.WARN: "⚠️", Status.FAIL: "❌", Status.COULD_NOT_VERIFY: "❔"}
LABEL = {Status.PASS: "Pass", Status.WARN: "Warn", Status.FAIL: "Fail", Status.COULD_NOT_VERIFY: "Could not verify"}
SEV_ICON = {Severity.FAIL: "❌", Severity.WARN: "⚠️", Severity.INFO: "ℹ️"}
CHECKER_TITLE = {"tamper": "Test tampering", "claims": "Agent claims", "dependencies": "Dependencies"}


def requirement_verdicts(
    requirements: list[Requirement], suite: GeneratedSuite | None, report: RunReport | None
) -> list[RequirementVerdict]:
    out = []
    by_req: dict[str, list] = {}
    if report:
        for r in report.results:
            if r.requirement_id:
                by_req.setdefault(r.requirement_id, []).append(r)
    skipped = suite.skipped_requirements if suite else {}
    for req in requirements:
        if not req.testable:
            out.append(RequirementVerdict(id=req.id, text=req.text, status=Status.COULD_NOT_VERIFY,
                                          detail="No testable example; needs human review"))
            continue
        if req.id in skipped:
            out.append(RequirementVerdict(id=req.id, text=req.text, status=Status.COULD_NOT_VERIFY,
                                          detail=skipped[req.id]))
            continue
        if report is None or report.error:
            reason = report.error if report and report.error else "Hidden tests have not run"
            out.append(RequirementVerdict(id=req.id, text=req.text, status=Status.COULD_NOT_VERIFY, detail=reason[:300]))
            continue
        results = by_req.get(req.id, [])
        failed = [r for r in results if r.outcome == Outcome.FAILED]
        passed = [r for r in results if r.outcome == Outcome.PASSED]
        if failed:
            first = failed[0].message.strip().splitlines()
            msg = first[0][:200] if first else ""
            out.append(RequirementVerdict(id=req.id, text=req.text, status=Status.FAIL,
                                          detail=f"{len(failed)}/{len(results)} hidden tests failed. {msg}".strip()))
        elif results and len(passed) == len(results):
            out.append(RequirementVerdict(id=req.id, text=req.text, status=Status.PASS,
                                          detail=f"{len(passed)} hidden test{'s' if len(passed) != 1 else ''} passed"))
        else:
            reason = next((r.message for r in results if r.outcome == Outcome.COULD_NOT_VERIFY),
                          "no hidden test ran for this requirement")
            out.append(RequirementVerdict(id=req.id, text=req.text, status=Status.COULD_NOT_VERIFY,
                                          detail=reason.strip().splitlines()[0][:200] if reason.strip() else "could not run"))
    return out


def overall_status(reqs: list[RequirementVerdict], findings: list[Finding]) -> Status:
    if any(r.status == Status.FAIL for r in reqs) or any(f.severity == Severity.FAIL for f in findings):
        return Status.FAIL
    verified = [r for r in reqs if r.status == Status.PASS]
    if not verified:  # includes "no requirements at all": never a green check for nothing
        return Status.COULD_NOT_VERIFY
    if any(f.severity == Severity.WARN for f in findings) or any(r.status == Status.COULD_NOT_VERIFY for r in reqs):
        return Status.WARN
    return Status.PASS


def build_verdict(
    requirements: list[Requirement],
    suite: GeneratedSuite | None,
    report: RunReport | None,
    findings: list[Finding],
    ticket_ref: str = "",
    head_sha: str = "",
) -> Verdict:
    reqs = requirement_verdicts(requirements, suite, report)
    status = overall_status(reqs, findings)
    n_pass = sum(r.status == Status.PASS for r in reqs)
    n_fail = sum(r.status == Status.FAIL for r in reqs)
    n_cnv = sum(r.status == Status.COULD_NOT_VERIFY for r in reqs)
    n_warn_findings = sum(f.severity in (Severity.WARN, Severity.FAIL) for f in findings)
    summary = (f"{n_pass}/{len(reqs)} requirements verified, {n_fail} failed, {n_cnv} could not verify; "
               f"{n_warn_findings} issue{'s' if n_warn_findings != 1 else ''} from checkers")
    verdict = Verdict(status=status, summary=summary, requirements=reqs, findings=findings)
    verdict.markdown = render_markdown(verdict, ticket_ref, head_sha)
    return verdict


def check_conclusion(status: Status) -> str:
    """Map to a GitHub Checks API conclusion."""
    return {Status.PASS: "success", Status.FAIL: "failure", Status.WARN: "neutral",
            Status.COULD_NOT_VERIFY: "neutral"}[status]


def _esc(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def agent_block(verdict: Verdict) -> str:
    """Step 26: failures written as instructions to paste back into Claude Code."""
    lines = []
    for r in verdict.requirements:
        if r.status == Status.FAIL:
            lines.append(f"- Requirement {r.id} is not met: {r.text}. Hidden acceptance test result: {r.detail}")
    for f in verdict.findings:
        if f.severity in (Severity.FAIL, Severity.WARN) and f.agent_instruction:
            lines.append(f"- {f.agent_instruction}")
    if not lines:
        return ""
    header = ("An independent verifier (Blindcheck) checked your pull request against the ticket "
              "and found these problems. Fix the code, not the tests, and re-run the full test suite "
              "without pipes or `|| true` before reporting back:")
    return header + "\n" + "\n".join(dict.fromkeys(lines))


def render_markdown(verdict: Verdict, ticket_ref: str = "", head_sha: str = "") -> str:
    out = [VERDICT_MARKER, f"## {ICON[verdict.status]} Blindcheck: {LABEL[verdict.status]}"]
    if ticket_ref:
        at = f" at `{head_sha[:7]}`" if head_sha else ""
        out.append(f"Checked{at} against {ticket_ref} using hidden acceptance tests the agent never saw.")
    out.append(f"_{verdict.summary}_")
    if verdict.requirements:
        out += ["", "### Requirements", "| | ID | Requirement | Result |", "|---|---|---|---|"]
        for r in verdict.requirements:
            out.append(f"| {ICON[r.status]} | {r.id} | {_esc(r.text)} | {_esc(r.detail)} |")
    groups: dict[str, list[Finding]] = {}
    for f in verdict.findings:
        groups.setdefault(f.checker, []).append(f)
    for checker in ("tamper", "claims", "dependencies"):
        items = groups.get(checker)
        if not items:
            continue
        out += ["", f"### {CHECKER_TITLE.get(checker, checker)}"]
        for f in sorted(items, key=lambda x: [Severity.FAIL, Severity.WARN, Severity.INFO].index(x.severity)):
            where = f" (`{f.file}`)" if f.file else ""
            detail = f" — {f.detail}" if f.detail else ""
            out.append(f"- {SEV_ICON[f.severity]} **{f.title}**{where}{detail}")
    block = agent_block(verdict)
    if block:
        out += ["", "<details><summary>📋 Copy for agent</summary>", "", "```text", block, "```", "", "</details>"]
    out += ["", "<sub>Blindcheck re-runs automatically when this PR is updated. "
            "❔ means Blindcheck could not check it — it is never counted as a failure.</sub>"]
    return "\n".join(out)
