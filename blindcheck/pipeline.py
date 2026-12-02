"""Orchestration of the seven parts. Pure helpers first, then GitHub/DB job handlers."""

from __future__ import annotations

import logging
import re
import tempfile
from collections.abc import Callable
from pathlib import Path

from sqlalchemy import select

from . import db
from .checkers import claims as claims_checker
from .checkers import deps as deps_checker
from .checkers import tamper as tamper_checker
from .config import Settings, get_settings
from .github import GitHubAPI, GitHubApp
from .interface import extract_interface, interface_hash
from .interpreter import (
    REQUIREMENTS_MARKER,
    apply_answers,
    interpret_ticket,
    is_confirm,
    looks_like_answers,
    render_requirements_comment,
)
from .llm import LLM, LLMError, get_llm
from .schemas import Finding, GeneratedSuite, Interpretation, Requirement, RunReport, Status, Verdict
from .testgen import build_context, generate_tests
from .vault import Vault, VaultError
from .verdict import LABEL, VERDICT_MARKER, build_verdict, check_conclusion

log = logging.getLogger("blindcheck.pipeline")

LINK = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+#(\d+)", re.IGNORECASE)
BRANCH_LINK = re.compile(r"(?:^|/)(?:(?:issue|gh|ticket)[-_]?)?(\d+)(?:[-_]|$)", re.IGNORECASE)


# =========================================================================== pure helpers


def linked_issue(pr_body: str | None, head_branch: str = "") -> int | None:
    m = LINK.search(pr_body or "")
    if m:
        return int(m.group(1))
    m = BRANCH_LINK.search(head_branch or "")
    return int(m.group(1)) if m else None


def write_tree(files: dict[str, str], root: Path) -> Path:
    for rel, content in files.items():
        dest = (root / rel).resolve()
        if not dest.is_relative_to(root.resolve()):
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
    return root


def prepare_tests(llm: LLM, requirements: list[Requirement], head_root: Path,
                  settings: Settings | None = None) -> tuple[str, GeneratedSuite]:
    settings = settings or get_settings()
    iface = extract_interface(head_root)
    ctx = build_context(head_root, iface)
    suite = generate_tests(llm, requirements, iface, ctx, max_attempts=settings.testgen_max_attempts)
    return interface_hash(iface), suite


def static_checks(base_files: dict[str, str], head_files: dict[str, str], offline: bool,
                  pypi: deps_checker.PyPIClient | None = None) -> tuple[tamper_checker.TamperAnalysis, list[Finding]]:
    analysis = tamper_checker.analyze(base_files, head_files)
    dep_findings = deps_checker.check_dependencies(base_files, head_files, pypi=pypi, offline=offline)
    return analysis, dep_findings


def finalize(llm: LLM, requirements: list[Requirement], suite: GeneratedSuite | None, report: RunReport | None,
             analysis: tamper_checker.TamperAnalysis, dep_findings: list[Finding], transcript: str | None,
             ticket_ref: str = "") -> Verdict:
    rerun_error = None
    if report is None:
        rerun_error = "hidden tests did not run"
    elif report.clean_rerun_error or not report.clean_rerun:
        rerun_error = report.clean_rerun_error or "clean re-run did not run"
    findings = tamper_checker.confirm(analysis, report.clean_rerun if report else [], rerun_error)
    findings += claims_checker.check_claims(llm, transcript)
    findings += dep_findings
    return build_verdict(requirements, suite, report, findings, ticket_ref)


def requirements_of(ticket: db.Ticket) -> list[Requirement]:
    return Interpretation.model_validate(ticket.interpretation or {"requirements": []}).requirements


def analysis_to_json(a: tamper_checker.TamperAnalysis) -> dict:
    return {"findings": [f.model_dump(mode="json") for f in a.findings], "restore_files": a.restore_files,
            "kinds": {k: sorted(v) for k, v in a.kinds.items()}}


def analysis_from_json(d: dict | None) -> tamper_checker.TamperAnalysis:
    d = d or {}
    return tamper_checker.TamperAnalysis(
        findings=[Finding.model_validate(f) for f in d.get("findings", [])],
        restore_files=d.get("restore_files", {}),
        kinds={k: set(v) for k, v in d.get("kinds", {}).items()},
    )


# =========================================================================== service wiring

_github_factory: Callable[[int | None], GitHubAPI] | None = None
_llm_factory: Callable[[], LLM] | None = None


def set_github_factory(factory: Callable[[int | None], GitHubAPI] | None) -> None:
    global _github_factory
    _github_factory = factory


def set_llm_factory(factory: Callable[[], LLM] | None) -> None:
    global _llm_factory
    _llm_factory = factory


_app: GitHubApp | None = None


def github_for(installation_id: int | None) -> GitHubAPI:
    global _app
    if _github_factory:
        return _github_factory(installation_id)
    if installation_id is None:
        raise RuntimeError("no GitHub installation id")
    _app = _app or GitHubApp()
    return _app.client(installation_id)


def llm() -> LLM:
    return _llm_factory() if _llm_factory else get_llm()


def _upsert_comment(gh: GitHubAPI, repo: str, number: int, marker: str, body: str, known_id: int | None) -> int:
    cid = known_id or gh.find_comment(repo, number, marker)
    if cid:
        gh.update_comment(repo, cid, body)
        return cid
    return gh.create_comment(repo, number, body)


# =========================================================================== issue handlers (steps 13-15)


def handle_issue_labeled(repo: str, number: int, title: str, body: str, installation_id: int | None = None) -> None:
    gh = github_for(installation_id)
    try:
        interp = interpret_ticket(llm(), title, body)
    except LLMError as exc:
        gh.create_comment(repo, number, f"{REQUIREMENTS_MARKER}\n⚠️ Blindcheck could not interpret this ticket: {exc}")
        return
    with db.session_scope() as s:
        ticket = db.get_ticket(s, repo, number) or db.Ticket(repo=repo, issue_number=number)
        if ticket.status == "locked":
            return
        ticket.installation_id = installation_id
        ticket.title, ticket.body = title, body or ""
        ticket.interpretation = interp.model_dump(mode="json")
        ticket.status = "awaiting_confirmation"
        s.add(ticket)
        s.flush()
        ticket.comment_id = _upsert_comment(gh, repo, number, REQUIREMENTS_MARKER,
                                            render_requirements_comment(interp), ticket.comment_id)


def handle_issue_edited(repo: str, number: int, title: str, body: str, installation_id: int | None = None) -> None:
    with db.session_scope() as s:
        ticket = db.get_ticket(s, repo, number)
        if ticket is None or ticket.status == "locked":
            return
    handle_issue_labeled(repo, number, title, body, installation_id)


def handle_issue_comment(repo: str, number: int, comment: str, author: str,
                         installation_id: int | None = None) -> None:
    if VERDICT_MARKER in comment or REQUIREMENTS_MARKER in comment:
        return  # our own comment
    gh = github_for(installation_id)
    with db.session_scope() as s:
        ticket = db.get_ticket(s, repo, number)
        if ticket is None or ticket.status == "locked" or not ticket.interpretation:
            return
        interp = Interpretation.model_validate(ticket.interpretation)
        if looks_like_answers(comment):
            try:
                interp = apply_answers(llm(), ticket.title, ticket.body, interp, comment)
            except LLMError as exc:
                gh.create_comment(repo, number, f"⚠️ Blindcheck could not apply your answers: {exc}")
                return
            ticket.interpretation = interp.model_dump(mode="json")
        if is_confirm(comment):
            ticket.status = "locked"
            ticket.locked_by = author
            ticket.locked_at = db.utcnow()
            body = render_requirements_comment(interp, locked=True)
        elif looks_like_answers(comment):
            body = render_requirements_comment(interp)
        else:
            return
        ticket.comment_id = _upsert_comment(gh, repo, number, REQUIREMENTS_MARKER, body, ticket.comment_id)


# =========================================================================== PR handlers (steps 16-19, 22, 24, 27)


def handle_pull_request(repo: str, pr_number: int, head_sha: str, base_sha: str, head_branch: str,
                        pr_body: str, installation_id: int | None = None) -> int | None:
    settings = get_settings()
    issue = linked_issue(pr_body, head_branch)
    if issue is None:
        return None
    gh = github_for(installation_id)
    with db.session_scope() as s:
        ticket = db.get_ticket(s, repo, issue)
        if ticket is None:
            return None
        if ticket.status != "locked":
            rid = gh.create_check_run(repo, head_sha, "completed", "Requirements not confirmed",
                                      f"Confirm the requirements on #{issue} with `/confirm` first.")
            gh.update_check_run(repo, rid, "completed", "Requirements not confirmed",
                                f"Confirm the requirements on #{issue} with `/confirm` first.", conclusion="neutral")
            return None
        requirements = requirements_of(ticket)
        existing = s.scalar(select(db.Verification).where(
            db.Verification.repo == repo, db.Verification.pr_number == pr_number,
            db.Verification.head_sha == head_sha))
        if existing:
            return existing.id
        previous = s.scalar(select(db.Verification).where(
            db.Verification.repo == repo, db.Verification.pr_number == pr_number,
            db.Verification.status.in_(("ready", "completed"))).order_by(db.Verification.id.desc()).limit(1))
        prev_hash, prev_key, prev_skipped = (
            (previous.interface_hash, previous.vault_key, previous.skipped_requirements) if previous else ("", "", None))
        v = db.Verification(repo=repo, pr_number=pr_number, head_sha=head_sha, base_sha=base_sha,
                            head_branch=head_branch, ticket_id=ticket.id, installation_id=installation_id)
        s.add(v)
        s.flush()
        vid = v.id
        v.check_run_id = gh.create_check_run(repo, head_sha, "in_progress", "Generating hidden acceptance tests",
                                             f"Verifying against #{issue}.")
        check_run_id = v.check_run_id

    try:
        head_files = gh.snapshot(repo, head_sha)
        base_files = gh.snapshot(repo, base_sha) if base_sha else {}
        vault = Vault()
        with tempfile.TemporaryDirectory(prefix="bc-head-") as tmp:
            root = write_tree(head_files, Path(tmp))
            iface = extract_interface(root)
            ihash = interface_hash(iface)
            if prev_key and prev_hash == ihash:
                key, skipped = prev_key, prev_skipped or {}
                vault.get_suite(key)  # make sure it still exists
            else:
                _, suite = prepare_tests(llm(), requirements, root, settings)
                key = Vault.key_for(repo, pr_number, ihash)
                vault.put_suite(key, suite)
                skipped = suite.skipped_requirements
        analysis, dep_findings = static_checks(base_files, head_files, offline=settings.offline)
        del head_files, base_files  # customer code is not kept
    except (LLMError, VaultError, OSError, RuntimeError) as exc:
        log.exception("preparing verification %s failed", vid)
        _fail_verification(vid, gh, repo, check_run_id, f"Could not prepare hidden tests: {exc}")
        return vid

    with db.session_scope() as s:
        v = s.get(db.Verification, vid)
        assert v is not None
        v.interface_hash, v.vault_key, v.skipped_requirements = ihash, key, skipped
        v.tamper = analysis_to_json(analysis)
        v.dependency_findings = [f.model_dump(mode="json") for f in dep_findings]
        v.status = "ready"
    gh.update_check_run(repo, check_run_id, "in_progress", "Waiting for the Blindcheck runner",
                        "Hidden tests are ready. The Blindcheck GitHub Action will fetch and run them.")
    return vid


def _fail_verification(vid: int, gh: GitHubAPI, repo: str, check_run_id: int | None, message: str) -> None:
    with db.session_scope() as s:
        v = s.get(db.Verification, vid)
        if v:
            v.status, v.error = "error", message
    if check_run_id:
        gh.update_check_run(repo, check_run_id, "completed", "Could not verify", message, conclusion="neutral")


# =========================================================================== runner callbacks (steps 20, 25-26)


def runner_manifest(repo: str, pr_number: int, head_sha: str) -> dict:
    from .vault import issue_token

    with db.session_scope() as s:
        v = s.scalar(select(db.Verification).where(
            db.Verification.repo == repo, db.Verification.pr_number == pr_number,
            db.Verification.head_sha == head_sha))
        if v is None:
            return {"status": "not_found"}
        if v.status == "generating":
            return {"status": "generating", "verification_id": v.id}
        if v.status == "error":
            return {"status": "error", "verification_id": v.id, "error": v.error}
        restore = (v.tamper or {}).get("restore_files", {})
        return {
            "status": v.status,
            "verification_id": v.id,
            "base_sha": v.base_sha,
            "restore_paths": sorted(restore),
            "token": issue_token({"vid": v.id, "repo": repo, "scope": "runner"}),
        }


def runner_tests(verification_id: int) -> tuple[GeneratedSuite, dict[str, str]]:
    with db.session_scope() as s:
        v = s.get(db.Verification, verification_id)
        if v is None or not v.vault_key:
            raise VaultError("verification has no tests")
        key, restore = v.vault_key, (v.tamper or {}).get("restore_files", {})
    return Vault().get_suite(key), restore


def complete_verification(verification_id: int, report: RunReport) -> Verdict | None:
    with db.session_scope() as s:
        v = s.get(db.Verification, verification_id)
        if v is None:
            return None
        ticket = s.get(db.Ticket, v.ticket_id) if v.ticket_id else None
        requirements = requirements_of(ticket) if ticket else []
        transcript = db.latest_transcript(s, v.repo, v.head_branch)
        transcript_text = transcript.content if transcript else None
        repo, pr_number, check_run_id, installation_id = v.repo, v.pr_number, v.check_run_id, v.installation_id
        analysis = analysis_from_json(v.tamper)
        dep_findings = [Finding.model_validate(f) for f in (v.dependency_findings or [])]
        suite = GeneratedSuite(tests=[], skipped_requirements=v.skipped_requirements or {})
        issue_number = ticket.issue_number if ticket else None

    verdict = finalize(llm(), requirements, suite, report, analysis, dep_findings, transcript_text,
                       ticket_ref=f"#{issue_number}" if issue_number else "")
    gh = github_for(installation_id)
    _upsert_comment(gh, repo, pr_number, VERDICT_MARKER, verdict.markdown, None)
    if check_run_id:
        gh.update_check_run(repo, check_run_id, "completed", f"Blindcheck: {LABEL[verdict.status]}",
                            verdict.summary, conclusion=check_conclusion(verdict.status), text=verdict.markdown)
    with db.session_scope() as s:
        v = s.get(db.Verification, verification_id)
        assert v is not None
        v.report = report.model_dump(mode="json")
        v.verdict = verdict.model_dump(mode="json", exclude={"markdown"})
        v.status = "completed"
    if verdict.status == Status.FAIL:
        log.info("verification %s failed", verification_id)
    return verdict


def store_transcript(repo: str, branch: str, content: str) -> int:
    with db.session_scope() as s:
        rec = db.TranscriptRecord(repo=repo, branch=branch, content=content)
        s.add(rec)
        s.flush()
        return rec.id
