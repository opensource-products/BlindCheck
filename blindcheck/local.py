"""Run the full pipeline on a local case directory - no GitHub, no database.

Used by `blindcheck demo` (automated pipeline) and `blindcheck concierge`
(Phase 0: hand-written acceptance tests). A case directory looks like:

    case/
      ticket.md          "# Title" on the first line, then the ticket body
      base/              the project before the PR
      pr/                the project after the PR
      answers.md         optional: developer answers to the interpreter's questions
      transcript.jsonl   optional: the agent's Claude Code session log
      acceptance/        optional: hand-written acceptance tests (test_R1_*.py ...)
      meta.json          optional: {"expected": "pass|warn|fail", "gap": "...", "summary": "..."}
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path

from . import runner
from .config import get_settings
from .interpreter import apply_answers, interpret_ticket, render_requirements_comment
from .llm import LLM, get_llm
from .pipeline import finalize, prepare_tests, static_checks
from .schemas import GeneratedSuite, GeneratedTest, Interpretation, RunReport, Status, Verdict
from .vault import Vault

SKIP = {".git", ".venv", "__pycache__", ".pytest_cache"}


def read_tree(root: Path) -> dict[str, str]:
    files: dict[str, str] = {}
    if not root.is_dir():
        return files
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if p.is_file() and not any(part in SKIP for part in rel.parts):
            try:
                files[rel.as_posix()] = p.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
    return files


def read_ticket(case: Path) -> tuple[str, str]:
    text = (case / "ticket.md").read_text(encoding="utf-8")
    first, _, rest = text.partition("\n")
    return first.lstrip("# ").strip(), rest.strip()


@dataclass
class CaseResult:
    name: str
    interpretation: Interpretation
    suite: GeneratedSuite
    report: RunReport
    verdict: Verdict
    meta: dict = field(default_factory=dict)
    log: list[str] = field(default_factory=list)


def _hand_written_suite(case: Path) -> GeneratedSuite:
    tests = []
    for p in sorted((case / "acceptance").glob("test_*.py")):
        code = p.read_text(encoding="utf-8")
        rid = next((tok for tok in p.stem.split("_") if tok.startswith("R") and tok[1:].isdigit()), "R?")
        tests.append(GeneratedTest(requirement_id=rid, filename=p.name, code=code))
    return GeneratedSuite(tests=tests)


def evaluate_case(case: str | Path, llm: LLM | None = None, mode: str = "auto", offline: bool = True,
                  echo=None) -> CaseResult:
    """mode='auto' runs interpreter + test generator; mode='concierge' uses acceptance/ tests."""
    case = Path(case)
    llm = llm or get_llm()
    settings = get_settings()
    say = echo or (lambda _m: None)
    log: list[str] = []

    def step(msg: str) -> None:
        log.append(msg)
        say(msg)

    title, body = read_ticket(case)
    meta = json.loads((case / "meta.json").read_text()) if (case / "meta.json").exists() else {}
    meta.setdefault("title", title)

    step(f"① Interpreter ({llm.name}): reading ticket “{title}”")
    interp = interpret_ticket(llm, title, body)
    answers_file = case / "answers.md"
    if interp.open_questions and answers_file.exists():
        step(f"   {len(interp.open_questions)} open question(s); applying developer answers from answers.md")
        interp = apply_answers(llm, title, body, interp, answers_file.read_text(encoding="utf-8"))
    step(f"   {len(interp.requirements)} requirements; developer confirms with /confirm → locked")
    requirements = interp.requirements

    base_dir, pr_dir = case / "base", case / "pr"
    if mode == "concierge":
        suite = _hand_written_suite(case)
        covered = {t.requirement_id for t in suite.tests}
        for r in requirements:
            r.testable = r.id in covered
        step(f"② Using {len(suite.tests)} hand-written acceptance test file(s)")
    else:
        step("② Test generator: extracting public interface with ast (no function bodies)")
        ihash, suite = prepare_tests(llm, requirements, pr_dir, settings)
        step(f"   interface {ihash}; {len(suite.tests)} hidden test file(s); "
             f"{len(suite.skipped_requirements)} requirement(s) skipped")
        vault = Vault()
        key = Vault.key_for(f"local/{case.name}", 0, ihash)
        vault.put_suite(key, suite)
        suite = vault.get_suite(key)
        vault.delete(key)
        step("③ Vault: tests encrypted, stored, fetched back and deleted")

    base_files, pr_files = read_tree(base_dir), read_tree(pr_dir)
    step("④ Checkers: tamper diff and dependency diff")
    analysis, dep_findings = static_checks(base_files, pr_files, offline=offline)

    step("⑤ Runner: hidden tests against PR code" + (", plus clean re-run of original tests"
                                                      if analysis.restore_files else ""))
    report = runner.run_hidden_tests(pr_dir, suite, timeout_s=settings.test_timeout_s,
                                     overrides=analysis.base_conftests)
    if analysis.restore_files:
        report.clean_rerun, report.clean_rerun_error = runner.clean_rerun(
            pr_dir, analysis.restore_files, timeout_s=settings.test_timeout_s, targets=analysis.targets,
            overrides=analysis.base_conftests)

    transcript_file = case / "transcript.jsonl"
    transcript = transcript_file.read_text(encoding="utf-8") if transcript_file.exists() else None
    step("⑥ Claim checker: " + ("session transcript found" if transcript else "no transcript"))
    verdict = finalize(llm, requirements, suite, report, analysis, dep_findings, transcript,
                       ticket_ref=f"ticket “{title}”")
    step(f"⑦ Verdict: {verdict.status.value.upper()} — {verdict.summary}")
    return CaseResult(case.name, interp, suite, report, verdict, meta, log)


def list_cases(root: str | Path) -> list[Path]:
    root = Path(root)
    if (root / "ticket.md").exists():
        return [root]
    return sorted(p for p in root.iterdir() if (p / "ticket.md").exists())


def expected_matches(expected: str | None, status: Status) -> bool | None:
    if not expected:
        return None
    return expected == status.value


def write_results(results: list[CaseResult], out_dir: str | Path) -> Path:
    """Phase 0 spreadsheet (CSV), one verdict file per case, and a gate summary."""
    out = Path(out_dir)
    (out / "verdicts").mkdir(parents=True, exist_ok=True)
    rows = []
    for r in results:
        v = r.verdict
        counts = {s: sum(x.status == s for x in v.requirements) for s in Status}
        by_checker: dict[str, int] = {}
        for f in v.findings:
            if f.severity.value != "info":
                by_checker[f.checker] = by_checker.get(f.checker, 0) + 1
        real_gap = r.meta.get("expected") in ("fail", "warn")
        caught = v.status in (Status.FAIL, Status.WARN)
        rows.append({
            "case": r.name,
            "ticket": read_ticket_title(r),
            "planted_gap": r.meta.get("gap", ""),
            "expected": r.meta.get("expected", ""),
            "verdict": v.status.value,
            "matches_expected": expected_matches(r.meta.get("expected"), v.status),
            "requirements": len(v.requirements),
            "req_pass": counts[Status.PASS],
            "req_fail": counts[Status.FAIL],
            "req_could_not_verify": counts[Status.COULD_NOT_VERIFY],
            "tamper_flags": by_checker.get("tamper", 0),
            "claim_flags": by_checker.get("claims", 0),
            "dependency_flags": by_checker.get("dependencies", 0),
            "real_gap": real_gap,
            "caught": caught,
            "false_alarm": (not real_gap) and v.status == Status.FAIL,
        })
        (out / "verdicts" / f"{r.name}.md").write_text(v.markdown, encoding="utf-8")
    csv_path = out / "results.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["case"])
        writer.writeheader()
        writer.writerows(rows)
    (out / "summary.md").write_text(summary_markdown(rows), encoding="utf-8")
    return csv_path


def read_ticket_title(r: CaseResult) -> str:
    return r.meta.get("title") or r.name


def summary_markdown(rows: list[dict]) -> str:
    n = len(rows)
    gaps = [r for r in rows if r["real_gap"]]
    clean = [r for r in rows if not r["real_gap"]]
    caught = [r for r in gaps if r["caught"]]
    false_alarms = [r for r in clean if r["false_alarm"]]
    noisy = [r for r in clean if r["verdict"] == "warn"]
    matches = [r for r in rows if r["matches_expected"]]
    lines = [
        "# Phase 0 concierge results",
        "",
        f"- Cases: **{n}** ({len(gaps)} with a planted gap, {len(clean)} correct)",
        f"- Gaps caught: **{len(caught)}/{len(gaps)}**" + (f" ({100 * len(caught) // len(gaps)}%)" if gaps else ""),
        f"- False alarms (correct PR marked fail): **{len(false_alarms)}/{len(clean)}**",
        f"- Correct PRs with a warning: {len(noisy)}/{len(clean)}",
        f"- Verdict matched the expected verdict: {len(matches)}/{n}",
        "",
        "## Gate (from the build plan)",
        f"- 3+ of 20 PRs have real gaps: {'✅' if len(gaps) >= 3 else '❌'} ({len(gaps)})",
        "- 2+ leads would pay $20/dev/month: ⏳ needs the interviews (see docs/phase0/interview-guide.md)",
        "",
        "> These cases are synthetic stand-ins written to exercise every checker. Replace them with",
        "> real merged agent PRs from friendly teams to make the gate decision.",
        "",
        "| Case | Planted gap | Expected | Verdict | Req pass/fail/❔ | Tamper | Claims | Deps |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        mark = "" if r["matches_expected"] in (True, None) else " ⚠️"
        lines.append(
            f"| {r['case']} | {r['planted_gap'] or '—'} | {r['expected'] or '—'} | {r['verdict']}{mark} | "
            f"{r['req_pass']}/{r['req_fail']}/{r['req_could_not_verify']} | {r['tamper_flags']} | "
            f"{r['claim_flags']} | {r['dependency_flags']} |"
        )
    return "\n".join(lines) + "\n"


def describe_requirements(interp: Interpretation) -> str:
    return render_requirements_comment(interp, locked=True)
