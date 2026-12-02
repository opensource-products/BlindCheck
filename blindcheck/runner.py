"""Steps 20-21: run hidden tests (and the clean re-run) in an isolated pytest process.

A test that cannot run - timeout, import error, missing dependency, fixture error -
is reported as COULD_NOT_VERIFY, never as a failure.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from .schemas import GeneratedSuite, Outcome, RunReport, TestResult

REQ_IN_NAME = re.compile(r"test_(R\d+)_")
# Failures that say "the test could not run here", not "the code is wrong".
ENV_ERRORS = ("ModuleNotFoundError", "ImportError", "No module named", "fixture '", "OperationalError",
              "ConnectionRefusedError", "async def functions are not natively supported",
              "ImproperlyConfigured", "DJANGO_SETTINGS_MODULE")
# A generated test calling the interface with the wrong signature is a test bug, not a code bug.
SIGNATURE_ERRORS = re.compile(
    r"TypeError: .*(unexpected keyword argument|required positional argument|required keyword-only argument|"
    r"got multiple values for argument|positional arguments? but \d+ (?:was|were) given|object is not callable)"
    # a guessed attribute on a project object (not None: None usually means a real bug)
    r"|AttributeError: '(?!NoneType)[A-Za-z_][\w.]*' object has no attribute")
HIDDEN_DIR = "_blindcheck_hidden"
COPY_IGNORE = shutil.ignore_patterns(".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache")


def _pythonpath(project: Path) -> str:
    paths = [str(project)]
    if (project / "src").is_dir():
        paths.append(str(project / "src"))
    existing = os.environ.get("PYTHONPATH")
    if existing:
        paths.append(existing)
    return os.pathsep.join(paths)


def run_pytest(
    project: Path,
    targets: list[str],
    timeout_s: int,
    rootdir: Path | None = None,
    python: str | None = None,
) -> tuple[list[TestResult], str | None]:
    """Run pytest on `targets` with cwd=project. Returns (results, run_error)."""
    with tempfile.TemporaryDirectory(prefix="bc-junit-") as tmp:
        junit = Path(tmp) / "junit.xml"
        cmd = [
            python or sys.executable, "-m", "pytest", *targets,
            f"--junitxml={junit}", "-p", "no:cacheprovider", "-q", "--no-header",
            "--continue-on-collection-errors",
            "-o", "junit_family=xunit2",
        ]
        if rootdir:
            cmd.append(f"--rootdir={rootdir}")
        env = dict(os.environ, PYTHONPATH=_pythonpath(project), PYTHONDONTWRITEBYTECODE="1")
        try:
            proc = subprocess.run(cmd, cwd=project, env=env, capture_output=True, text=True, timeout=timeout_s)
        except subprocess.TimeoutExpired:
            return [], f"pytest timed out after {timeout_s}s"
        except OSError as exc:  # e.g. the project's interpreter is missing
            return [], f"could not start pytest: {exc}"
        if not junit.exists():
            tail = (proc.stdout + proc.stderr)[-1500:]
            return [], f"pytest produced no report (exit {proc.returncode}): {tail}"
        results = parse_junit(junit.read_text())
        if proc.returncode in (3, 4) and not results:  # internal error / usage error
            return [], f"pytest exited {proc.returncode}: {(proc.stdout + proc.stderr)[-1500:]}"
        if proc.returncode == 5 and not results:
            return [], "pytest collected no tests"
        return results, None


def parse_junit(xml_text: str) -> list[TestResult]:
    root = ET.fromstring(xml_text)
    results: list[TestResult] = []
    for case in root.iter("testcase"):
        name = case.get("name", "")
        classname = case.get("classname", "")
        nodeid = f"{classname}::{name}" if classname else name
        m = REQ_IN_NAME.search(name) or REQ_IN_NAME.search(classname.replace(".", "_") + "_")
        rid = m.group(1) if m else None
        failure = case.find("failure")
        error = case.find("error")
        skipped = case.find("skipped")
        if failure is not None:
            msg = (failure.get("message") or "") + "\n" + (failure.text or "")
            cannot_run = any(e in msg for e in ENV_ERRORS) or SIGNATURE_ERRORS.search(msg)
            outcome = Outcome.COULD_NOT_VERIFY if cannot_run else Outcome.FAILED
            results.append(TestResult(nodeid=nodeid, requirement_id=rid, outcome=outcome, message=_trim(msg)))
        elif error is not None:
            msg = (error.get("message") or "") + "\n" + (error.text or "")
            results.append(TestResult(nodeid=nodeid, requirement_id=rid, outcome=Outcome.COULD_NOT_VERIFY,
                                      message=_trim(msg)))
        elif skipped is not None:
            results.append(TestResult(nodeid=nodeid, requirement_id=rid, outcome=Outcome.COULD_NOT_VERIFY,
                                      message="skipped: " + (skipped.get("message") or "")))
        else:
            results.append(TestResult(nodeid=nodeid, requirement_id=rid, outcome=Outcome.PASSED))
    return results


def _trim(msg: str, limit: int = 600) -> str:
    msg = msg.strip()
    return msg if len(msg) <= limit else msg[: limit - 3] + "..."


def apply_overrides(copy: Path, overrides: dict[str, str | None] | None) -> None:
    """Write base versions of files (conftest.py) into a copy; None removes a file the PR added."""
    for rel, content in (overrides or {}).items():
        dest = (copy / rel).resolve()
        if not dest.is_relative_to(copy.resolve()):
            continue  # refuse paths escaping the repo
        if content is None:
            dest.unlink(missing_ok=True)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")


def run_hidden_tests(project: str | Path, suite: GeneratedSuite, timeout_s: int = 120,
                     python: str | None = None, overrides: dict[str, str | None] | None = None) -> RunReport:
    """Run hidden tests inside a throwaway copy of the project, then delete the copy.

    Running inside the copy means the project's pytest config (pytest.ini / pyproject) and
    conftest.py fixtures apply, while the caller's checkout is never touched.
    """
    project = Path(project).resolve()
    start = time.monotonic()
    if not suite.tests:
        return RunReport(error=None, duration_s=0.0)
    with tempfile.TemporaryDirectory(prefix="bc-hidden-") as tmp:  # hidden tests never outlive the run
        copy = Path(tmp) / "repo"
        shutil.copytree(project, copy, ignore=COPY_IGNORE)
        apply_overrides(copy, overrides)  # never run hidden tests under conftest code the PR changed
        hidden = copy / HIDDEN_DIR
        hidden.mkdir()
        for t in suite.tests:
            (hidden / Path(t.filename).name).write_text(t.code, encoding="utf-8")
        results, err = run_pytest(copy, [HIDDEN_DIR], timeout_s, python=python)
    by_file = {Path(t.filename).stem: t.requirement_id for t in suite.tests}
    for r in results:  # collection errors are reported per file, not per test
        if r.requirement_id is None:
            stem = r.nodeid.split("::")[0].rsplit(".", 1)[-1]
            r.requirement_id = by_file.get(stem)
    return RunReport(results=results, error=err, duration_s=round(time.monotonic() - start, 2))


def clean_rerun(project: str | Path, base_tests: dict[str, str], timeout_s: int = 120,
                python: str | None = None, targets: list[str] | None = None,
                overrides: dict[str, str | None] | None = None) -> tuple[list[TestResult], str | None]:
    """Step 22: restore base versions of touched test files and run the touched tests on the PR code.

    `targets` are pytest node ids (file::test); when omitted, the restored files are run whole.
    Works on a throwaway copy so the caller's checkout is untouched.
    """
    if not base_tests:
        return [], None
    project = Path(project).resolve()
    with tempfile.TemporaryDirectory(prefix="bc-rerun-") as tmp:
        copy = Path(tmp) / "repo"
        shutil.copytree(project, copy, ignore=COPY_IGNORE)
        apply_overrides(copy, overrides)
        restored = []
        for rel, content in base_tests.items():
            dest = (copy / rel).resolve()
            if not dest.is_relative_to(copy.resolve()):
                continue  # refuse paths escaping the repo
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
            restored.append(rel)
        run = [t for t in (targets or []) if t.split("::", 1)[0] in restored] or restored
        if not run:
            return [], "nothing to re-run"
        return run_pytest(copy, run, timeout_s, python=python)
