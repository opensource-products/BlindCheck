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
from .schemas import (
    Finding,
    GeneratedSuite,
    Interpretation,
    Requirement,
    RunReport,
    Severity,
    Status,
    Verdict,
)
from .testgen import build_context, generate_tests
from .vault import Vault, VaultError
from .verdict import LABEL, VERDICT_MARKER, build_verdict, check_conclusion

log = logging.getLogger("blindcheck.pipeline")

LINK = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+#(\d+)", re.IGNORECASE)
# Only explicit prefixes link a branch: "issue-12-x", "fix/issue-12", "gh-12", "ticket_12".
# Plain numbers ("hotfix/2024-12-02", "feature/2024-cleanup") are never treated as issue links.
BRANCH_LINK = re.compile(r"(?:^|[/_-])(?:issue|gh|ticket)[-_]?(\d+)(?:[-_/]|$)", re.IGNORECASE)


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
             ticket_ref: str = "", head_sha: str = "") -> Verdict:
    rerun_error = None
    if report is None:
        rerun_error = "hidden tests did not run"
    elif report.clean_rerun_error or not report.clean_rerun:
        rerun_error = report.clean_rerun_error or "clean re-run did not run"
    findings = tamper_checker.confirm(analysis, report.clean_rerun if report else [], rerun_error)
    try:
        findings += claims_checker.check_claims(llm, transcript)
    except Exception as exc:  # an odd transcript must never block the verdict
        log.exception("claim checking failed")
        findings.append(Finding(checker="claims", severity=Severity.INFO, title="Claim checking failed",
                                detail=type(exc).__name__))
    findings += dep_findings
    return build_verdict(requirements, suite, report, findings, ticket_ref, head_sha=head_sha)


def requirements_of(ticket: db.Ticket) -> list[Requirement]:
    return Interpretation.model_validate(ticket.interpretation or {"requirements": []}).requirements


def analysis_to_json(a: tamper_checker.TamperAnalysis) -> dict:
    return {"findings": [f.model_dump(mode="json") for f in a.findings], "restore_files": a.restore_files,
            "targets": a.targets, "base_conftests": a.base_conftests}


def analysis_from_json(d: dict | None) -> tamper_checker.TamperAnalysis:
    d = d or {}
    return tamper_checker.TamperAnalysis(
        findings=[Finding.model_validate(f) for f in d.get("findings", [])],
        restore_files=d.get("restore_files", {}),
        targets=d.get("targets", []),
        base_conftests=d.get("base_conftests", {}),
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


TRUSTED_ASSOCIATIONS = {"OWNER", "MEMBER", "COLLABORATOR"}


def handle_issue_comment(repo: str, number: int, comment: str, author: str,
                         installation_id: int | None = None, association: str = "") -> None:
    if VERDICT_MARKER in comment or REQUIREMENTS_MARKER in comment:
        return  # our own comment
    if association.upper() not in TRUSTED_ASSOCIATIONS:
        return  # only maintainers may answer questions or lock the contract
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
            gh.create_check_run(repo, head_sha, "completed", "Requirements not confirmed",
                                f"Confirm the requirements on #{issue} with `/confirm`, then push again.",
                                conclusion="neutral")
            return None
        requirements = requirements_of(ticket)
        existing = s.scalar(select(db.Verification).where(
            db.Verification.repo == repo, db.Verification.pr_number == pr_number,
            db.Verification.head_sha == head_sha))
        if existing and not _retryable(existing):
            return existing.id
        if existing:  # errored or stuck: start over for this commit
            s.delete(existing)
            s.flush()
        previous = s.scalar(select(db.Verification).where(
            db.Verification.repo == repo, db.Verification.pr_number == pr_number,
            db.Verification.ticket_id == ticket.id,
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
        diff_base = base_sha
        if base_sha:
            try:  # diff against where the branch started, not the moving tip of the base branch
                diff_base = gh.merge_base(repo, base_sha, head_sha) or base_sha
            except Exception:
                log.warning("merge base lookup failed; diffing against the base tip")
        base_files = gh.snapshot(repo, diff_base) if diff_base else {}
        vault = Vault()
        with tempfile.TemporaryDirectory(prefix="bc-head-") as tmp:
            root = write_tree(head_files, Path(tmp))
            iface = extract_interface(root)
            ihash = interface_hash(iface)
            key = ""
            if prev_key and prev_hash == ihash:
                try:
                    vault.get_suite(prev_key)  # make sure it still exists and decrypts
                    key, skipped = prev_key, prev_skipped or {}
                except VaultError:
                    log.warning("vaulted tests %s unusable; regenerating", prev_key)
            if not key:
                _, suite = prepare_tests(llm(), requirements, root, settings)
                key = Vault.key_for(repo, pr_number, ihash)
                vault.put_suite(key, suite)
                skipped = suite.skipped_requirements
        analysis = tamper_checker.analyze(base_files, head_files)
    except Exception as exc:  # never leave a check run spinning
        log.exception("preparing verification %s failed", vid)
        _fail_verification(vid, gh, repo, check_run_id, f"Could not prepare hidden tests: {exc}")
        return vid
    try:  # a slow or broken dependency lookup must not cost the PR its hidden tests
        dep_findings = deps_checker.check_dependencies(base_files, head_files, offline=settings.offline)
    except Exception as exc:
        log.exception("dependency check failed")
        dep_findings = [Finding(checker="dependencies", severity=Severity.INFO,
                                title="Dependency check failed", detail=type(exc).__name__)]
    del head_files, base_files  # customer code is not kept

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


STUCK_AFTER_S = 15 * 60


def _retryable(v: db.Verification) -> bool:
    if v.status == "error":
        return True
    if v.status == "generating" and v.updated_at is not None:
        updated = v.updated_at if v.updated_at.tzinfo else v.updated_at.replace(tzinfo=db.utcnow().tzinfo)
        return (db.utcnow() - updated).total_seconds() > STUCK_AFTER_S
    return False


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


def runner_tests(verification_id: int) -> tuple[GeneratedSuite, dict[str, str], list[str], dict[str, str | None]]:
    with db.session_scope() as s:
        v = s.get(db.Verification, verification_id)
        if v is None or not v.vault_key:
            raise VaultError("verification has no tests")
        tamper = v.tamper or {}
        key, restore, targets = v.vault_key, tamper.get("restore_files", {}), tamper.get("targets", [])
        conftests = tamper.get("base_conftests", {})
    return Vault().get_suite(key), restore, targets, conftests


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
        head_sha = v.head_sha
        latest_id = s.scalar(select(db.Verification.id).where(
            db.Verification.repo == repo, db.Verification.pr_number == pr_number)
            .order_by(db.Verification.id.desc()).limit(1))
        is_latest = latest_id == verification_id

    ticket_ref = f"#{issue_number}" if issue_number else ""
    try:
        verdict = finalize(llm(), requirements, suite, report, analysis, dep_findings, transcript_text,
                           ticket_ref=ticket_ref, head_sha=head_sha)
    except Exception as exc:  # a checker bug must still produce a verdict
        log.exception("verdict for verification %s failed", verification_id)
        verdict = build_verdict(requirements, suite, None, [Finding(
            checker="blindcheck", severity=Severity.INFO, title="Internal error while checking",
            detail=str(exc)[:300])], ticket_ref)
        verdict.status = Status.COULD_NOT_VERIFY
    gh = github_for(installation_id)
    with db.session_scope() as s:  # record the verdict first, so a GitHub hiccup cannot lose it
        v = s.get(db.Verification, verification_id)
        assert v is not None
        v.status = "completed"
    try:  # the check run first: a failed comment must not leave the check spinning
        if check_run_id:
            gh.update_check_run(repo, check_run_id, "completed", f"Blindcheck: {LABEL[verdict.status]}",
                                verdict.summary, conclusion=check_conclusion(verdict.status), text=verdict.markdown)
    finally:
        if is_latest:  # a late run for an older commit must not overwrite the current verdict
            try:
                _upsert_comment(gh, repo, pr_number, VERDICT_MARKER, verdict.markdown, None)
            except Exception:
                log.exception("posting the verdict comment failed")
    with db.session_scope() as s:
        v = s.get(db.Verification, verification_id)
        assert v is not None
        v.report = report.model_dump(mode="json")
        v.verdict = verdict.model_dump(mode="json", exclude={"markdown"})
        v.status = "completed"
    if verdict.status == Status.FAIL:
        log.info("verification %s failed", verification_id)
    return verdict


RUNNER_REPORT_TIMEOUT_S = 45 * 60


def sweep_stale(now=None) -> int:
    """Close check runs whose runner never reported (fork PRs, failed CI, lost jobs).

    'ready' for 45 min or 'generating' for 15 min -> completed / neutral "could not verify".
    """
    now = now or db.utcnow()
    closed = 0
    with db.session_scope() as s:
        rows = s.scalars(select(db.Verification).where(db.Verification.status.in_(("ready", "generating")))).all()
        stale = []
        for v in rows:
            updated = v.updated_at if v.updated_at.tzinfo else v.updated_at.replace(tzinfo=now.tzinfo)
            limit = RUNNER_REPORT_TIMEOUT_S if v.status == "ready" else STUCK_AFTER_S
            if (now - updated).total_seconds() > limit:
                reason = ("The Blindcheck runner did not report (is the workflow installed? fork PRs get no "
                          "OIDC token)." if v.status == "ready" else "Preparing hidden tests did not finish.")
                v.status, v.error = "error", reason
                stale.append((v.repo, v.installation_id, v.check_run_id, reason))
    for repo, installation_id, check_run_id, reason in stale:
        try:
            if check_run_id:
                github_for(installation_id).update_check_run(repo, check_run_id, "completed", "Could not verify",
                                                             reason, conclusion="neutral")
            closed += 1
        except Exception:
            log.exception("could not close stale check run %s", check_run_id)
    return closed


def store_transcript(repo: str, branch: str, content: str) -> int:
    with db.session_scope() as s:
        rec = db.TranscriptRecord(repo=repo, branch=branch, content=content)
        s.add(rec)
        s.flush()
        return rec.id
