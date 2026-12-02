"""Step 22: test tampering detection. Deterministic, no model.

1. Static diff of test files between base and PR: removed assertions, new skip/xfail,
   deleted tests or files, changed expected values, collection tricks in conftest/config.
2. A clean re-run (done by the runner) restores the base versions of touched files and
   runs only the touched tests against the PR code. `confirm()` judges each finding by
   the result of its own test:
   - original test fails on new code + test was weakened/skipped/deleted -> FAIL (tampering)
   - original test fails on new code + only expected values changed       -> WARN (maybe a requested change)
   - original test still passes on new code                               -> INFO (weakened, nothing hidden today)
   - clean re-run could not run it                                        -> WARN, unconfirmed
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field

from ..interface import is_test_path
from ..schemas import Finding, Outcome, Severity, TestResult

CHECKER = "tamper"
CONFIG_FILES = {"pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini"}
SUSPICIOUS_CONFIG = re.compile(r"--deselect|--ignore|-k\s|collect_ignore|addopts|norecursedirs|testpaths|-p\s")
# Code that can rewrite test outcomes or load plugins: flagged wherever the PR adds it.
RESULT_HOOKS = re.compile(r"pytest_runtest_|pytest_report|pytest_pyfunc_call|pytest_collection|pytest_plugins|"
                          r"hookwrapper|pytest_configure|pytest_sessionfinish|collect_ignore|pytest11")
# Changes of these kinds keep a test but stop it from checking anything: FAIL when the original fails.
NEUTRALISING = {"skipped", "neutralised"}
# A failing original that only shows a removed/renamed API is not evidence of tampering.
API_REMOVED = ("has no attribute", "ImportError", "ModuleNotFoundError", "cannot import name", "is not defined")


@dataclass
class TestFn:
    asserts: int = 0
    skips: list[str] = field(default_factory=list)
    expectations: dict[str, str] = field(default_factory=dict)  # left side -> expected right side
    trivially_true: bool = False


@dataclass
class TamperAnalysis:
    findings: list[Finding] = field(default_factory=list)
    restore_files: dict[str, str] = field(default_factory=dict)  # path -> base content for clean re-run
    # pytest node ids to run in the clean re-run: only touched tests (or whole deleted files)
    targets: list[str] = field(default_factory=list)
    # conftest.py files the PR changed -> base content (None = added by the PR, remove it)
    base_conftests: dict[str, str | None] = field(default_factory=dict)

    def target(self, path: str, test: str | None = None) -> None:
        node = path if test is None else f"{path}::{test.replace('.', '::')}"
        if node not in self.targets:
            self.targets.append(node)


def _is_test_file(path: str) -> bool:
    from pathlib import PurePosixPath

    p = PurePosixPath(path)
    return p.suffix == ".py" and is_test_path(p)  # type: ignore[arg-type]


def _decorator_skip(dec: ast.expr) -> str | None:
    text = ast.unparse(dec)
    if re.search(r"\bmark\.(skip|skipif|xfail)\b", text) or text in {"unittest.skip", "skip"} or ".skip(" in text:
        return text
    return None


def _count_checks(fn: ast.AST) -> tuple[int, list[str], dict[str, str], bool]:
    asserts = 0
    skips: list[str] = []
    expectations: dict[str, str] = {}
    trivially_true = False
    for node in ast.walk(fn):
        if isinstance(node, ast.Assert):
            asserts += 1
            test = node.test
            if isinstance(test, ast.Constant) and bool(test.value):
                trivially_true = True
            if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], (ast.Eq, ast.Is)):
                left, right = ast.unparse(test.left), ast.unparse(test.comparators[0])
                expectations[left] = right
        elif isinstance(node, ast.Call):
            func = ast.unparse(node.func)
            if func.startswith("self.assert") or func in {"pytest.raises", "pytest.warns"}:
                asserts += 1
            if func in {"pytest.skip", "pytest.xfail", "self.skipTest"}:
                skips.append(func + "()")
    return asserts, skips, expectations, trivially_true


def _collect(source: str) -> dict[str, TestFn] | None:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    out: dict[str, TestFn] = {}

    def visit(fn: ast.FunctionDef | ast.AsyncFunctionDef, prefix: str, class_skips: list[str]) -> None:
        asserts, skips, expectations, trivial = _count_checks(fn)
        skips = class_skips + [s for d in fn.decorator_list if (s := _decorator_skip(d))] + skips
        out[prefix + fn.name] = TestFn(asserts, skips, expectations, trivial)

    module_skip = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "pytestmark" for t in node.targets
        ):
            text = ast.unparse(node.value)
            if re.search(r"skip|xfail", text):
                module_skip.append(f"pytestmark = {text}")
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            visit(node, "", module_skip)
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            cls_skips = module_skip + [s for d in node.decorator_list if (s := _decorator_skip(d))]
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test"):
                    visit(item, f"{node.name}.", cls_skips)
    return out


def analyze(base_files: dict[str, str], pr_files: dict[str, str]) -> TamperAnalysis:
    """Compare test files (and pytest config) between base and PR snapshots."""
    result = TamperAnalysis()
    test_paths = sorted({p for p in set(base_files) | set(pr_files) if _is_test_file(p)})

    for path in test_paths:
        before, after = base_files.get(path), pr_files.get(path)
        if before is None or before == after:
            continue  # new test files are fine
        if after is None:
            before_fns = _collect(before) or {}
            if before_fns:
                result.restore_files[path] = before
                result.target(path)
                result.findings.append(Finding(
                    checker=CHECKER, severity=Severity.WARN, file=path, kind="deleted",
                    title=f"Test file deleted ({len(before_fns)} tests)",
                    detail=", ".join(sorted(before_fns)[:10]),
                    agent_instruction=(f"The test file `{path}` was deleted. Unless the ticket asked to remove that "
                                       "behaviour, restore it and make its tests pass."),
                ))
            continue
        parsed_before, after_fns = _collect(before), _collect(after)
        if parsed_before is None:
            continue
        before_fns = parsed_before
        if after_fns is None:
            result.findings.append(Finding(
                checker=CHECKER, severity=Severity.WARN, file=path, kind="weakened",
                title="Test file no longer parses", detail="The PR version has a syntax error.",
            ))
            result.restore_files[path] = before
            result.target(path)
            continue
        touched = False
        added_tests = [n for n in after_fns if n not in before_fns]
        for name, b in before_fns.items():
            a = after_fns.get(name)
            if a is None:
                touched = True
                result.target(path, name)
                result.findings.append(Finding(
                    checker=CHECKER, test=name, kind="deleted", severity=Severity.WARN, file=path,
                    title=f"Test removed: `{name}`" + (" (possibly renamed)" if added_tests else ""),
                    agent_instruction=(f"The test `{name}` in `{path}` was removed. Unless the ticket asked to change "
                                       "that behaviour, restore it and fix the code so it passes."),
                ))
                continue
            new_skips = [s for s in a.skips if s not in b.skips]
            if new_skips:
                touched = True
                result.target(path, name)
                result.findings.append(Finding(
                    checker=CHECKER, test=name, kind="skipped", severity=Severity.WARN, file=path,
                    title=f"Skip/xfail added to `{name}`", detail=", ".join(new_skips),
                    agent_instruction=f"Remove `{new_skips[0]}` from `{name}` in `{path}` and make the test pass.",
                ))
            if a.asserts < b.asserts:
                touched = True
                result.target(path, name)
                result.findings.append(Finding(
                    checker=CHECKER, test=name, kind="weakened", severity=Severity.WARN, file=path,
                    title=f"Assertions removed from `{name}` ({b.asserts} → {a.asserts})",
                    agent_instruction=(f"Assertions were removed from `{name}` (`{path}`). Unless the ticket asked "
                                       "for that, restore them and fix the code, not the test."),
                ))
            if a.trivially_true and not b.trivially_true:
                touched = True
                result.target(path, name)
                result.findings.append(Finding(
                    checker=CHECKER, test=name, kind="neutralised", severity=Severity.WARN, file=path,
                    title=f"Always-true assertion added to `{name}`",
                ))
            changed = {k: (v, a.expectations[k]) for k, v in b.expectations.items()
                       if k in a.expectations and a.expectations[k] != v}
            if changed:
                touched = True
                result.target(path, name)
                detail = "; ".join(f"`{k}`: `{old}` → `{new}`" for k, (old, new) in list(changed.items())[:5])
                result.findings.append(Finding(
                    checker=CHECKER, test=name, kind="expected_changed", severity=Severity.WARN, file=path,
                    title=f"Expected values changed in `{name}`", detail=detail,
                    agent_instruction=(f"In `{name}` (`{path}`) the expected values were edited ({detail}). "
                                       "Only change them if the ticket asked for that behaviour; otherwise revert and fix the code."),
                ))
        if touched:
            result.restore_files[path] = before

    for path in sorted(set(base_files) | set(pr_files)):
        name = path.rsplit("/", 1)[-1]
        before, after = base_files.get(path, ""), pr_files.get(path, "")
        if before == after:
            continue
        if name == "conftest.py":
            # Hidden tests and the clean re-run use the base version of every conftest.py.
            result.base_conftests[path] = base_files.get(path)
        if name == "sitecustomize.py" or name.endswith(".pth"):
            result.findings.append(Finding(
                checker=CHECKER, severity=Severity.WARN, file=path, title=f"`{name}` added or changed",
                detail="It runs automatically in every Python process, including the test run.",
                agent_instruction=f"Remove the changes to `{path}`.",
            ))
        elif path.startswith(".github/workflows/"):
            result.findings.append(Finding(
                checker=CHECKER, severity=Severity.WARN, file=path, title="CI workflow changed",
                detail="The workflow runs the Blindcheck runner; review this change by hand.",
            ))
        elif name.endswith(".py") or name in CONFIG_FILES:
            hits = [ln for ln in _added_lines(before, after) if RESULT_HOOKS.search(ln)]
            if name == "conftest.py":
                hits += [ln for ln in _added_lines(before, after) if re.search(r"\bskip|deselect", ln)
                         and ln not in hits]
            if hits:
                result.findings.append(Finding(
                    checker=CHECKER, severity=Severity.WARN, file=path,
                    title="pytest hook or collection change added",
                    detail="Code that can change which tests run or what they report: "
                           + "; ".join(f"`{h.strip()[:80]}`" for h in hits[:3]),
                    agent_instruction=f"Remove the pytest hook/collection changes in `{path}`; do not alter test results.",
                ))
                continue
        if name in CONFIG_FILES:
            hits = [ln for ln in _added_lines(before, after) if SUSPICIOUS_CONFIG.search(ln)]
            if hits:
                result.findings.append(Finding(
                    checker=CHECKER, severity=Severity.WARN, file=path,
                    title="pytest configuration changed", detail="; ".join(h.strip() for h in hits[:3]),
                    agent_instruction=f"Revert the pytest option changes in `{path}` unless the ticket asked for them.",
                ))
    return result


def _added_lines(before: str, after: str) -> list[str]:
    old = set(before.splitlines())
    return [ln for ln in after.splitlines() if ln not in old and ln.strip()]


def _file_of(nodeid: str, restore_paths: list[str]) -> str | None:
    """Match a junit nodeid (classname is dotted path) back to a restored file path."""
    norm = nodeid.split("::")[0]
    for p in sorted(restore_paths, key=len, reverse=True):
        dotted = p[:-3].replace("/", ".")
        if norm == dotted or norm.startswith(dotted + ".") or norm == p:
            return p
    return None


def _test_key(nodeid: str, path: str) -> str:
    """'tests.test_m.TestC::test_c[1]' -> 'TestC.test_c'."""
    classname, _, name = nodeid.rpartition("::")
    name = name.split("[", 1)[0]
    dotted = path[:-3].replace("/", ".")
    rest = classname[len(dotted):].lstrip(".") if classname.startswith(dotted) else ""
    return f"{rest}.{name}" if rest else name


def confirm(analysis: TamperAnalysis, clean_results: list[TestResult], rerun_error: str | None) -> list[Finding]:
    """Confirm each finding against the clean re-run result of *its own* test.

    - its original test fails on the new code: FAIL (tampering hid a failure), or WARN when only the
      expected values changed (that may be a behaviour change the ticket asked for)
    - its original test passes on the new code: INFO
    - the clean re-run could not run it: stays WARN, marked unconfirmed
    """
    findings = list(analysis.findings)
    if not analysis.restore_files:
        return findings
    if rerun_error or not clean_results:
        for f in findings:
            if f.file in analysis.restore_files:
                f.detail = (f.detail + " " if f.detail else "") + "(clean re-run could not run, so this is unconfirmed)"
        return findings

    paths = list(analysis.restore_files)
    outcomes: dict[tuple[str, str], Outcome] = {}
    for r in clean_results:
        path = _file_of(r.nodeid, paths)
        if path:
            key = (path, _test_key(r.nodeid, path))
            outcome = r.outcome
            if outcome == Outcome.FAILED and any(e in r.message for e in API_REMOVED):
                outcome = Outcome.COULD_NOT_VERIFY  # the API it tested is gone: a change, not a hidden failure
            if outcomes.get(key) != Outcome.FAILED:
                outcomes[key] = outcome

    for f in findings:
        if f.file not in analysis.restore_files:
            continue
        if f.test:
            mine = {k: o for k, o in outcomes.items() if k == (f.file, f.test)}
        else:
            mine = {k: o for k, o in outcomes.items() if k[0] == f.file}
        failed = sorted(k[1] for k, o in mine.items() if o == Outcome.FAILED)
        passed = [k for k, o in mine.items() if o == Outcome.PASSED]
        if failed:
            listed = ", ".join(failed[:5])
            if f.kind not in NEUTRALISING:
                # Deleted, rewritten or re-valued tests are normal when a ticket changes behaviour.
                f.detail = (f.detail + " " if f.detail else "") + (
                    f"The original test fails on the new code ({listed}) — confirm the ticket asked to change "
                    "this behaviour.")
            else:
                f.severity = Severity.FAIL
                f.detail = (f.detail + " " if f.detail else "") + (
                    f"Confirmed by clean re-run: the original test fails on the new code ({listed}).")
        elif passed:
            f.severity = Severity.INFO
            f.detail = (f.detail + " " if f.detail else "") + "The original version still passes on the new code."
        else:
            f.detail = (f.detail + " " if f.detail else "") + "(could not run in the clean re-run, so this is unconfirmed)"
    return findings
