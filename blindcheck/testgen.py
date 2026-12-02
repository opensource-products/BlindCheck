"""Steps 17-18: generate hidden tests and reject broken ones before they cause false failures."""

from __future__ import annotations

import ast
import logging
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .interface import iter_source_files, module_name
from .llm import LLM, LLMError
from .schemas import GeneratedSuite, GeneratedTest, PublicInterface, Requirement

log = logging.getLogger("blindcheck.testgen")

ALWAYS_OK = {"pytest", "__future__"}


@dataclass
class ValidationContext:
    project_modules: set[str] = field(default_factory=set)
    module_names: dict[str, set[str]] = field(default_factory=dict)  # module -> public top-level names
    third_party: set[str] = field(default_factory=set)  # declared dependency import names


def build_context(project_root: str | Path, interface: PublicInterface) -> ValidationContext:
    from .checkers.deps import declared_packages  # local import avoids a cycle

    root = Path(project_root)
    ctx = ValidationContext()
    for _, rel in iter_source_files(root):
        mod = module_name(rel)
        if not mod:
            continue
        ctx.project_modules.add(mod)
        parts = mod.split(".")
        for i in range(1, len(parts)):
            ctx.project_modules.add(".".join(parts[:i]))
    for f in interface.functions:
        ctx.module_names.setdefault(f.module, set()).add(f.qualname)
    for c in interface.classes:
        ctx.module_names.setdefault(c.module, set()).add(c.name)
    ctx.third_party = {p.replace("-", "_").lower() for p in declared_packages(root)}
    return ctx


def validate_test(test: GeneratedTest, ctx: ValidationContext, valid_ids: set[str]) -> list[str]:
    """Return a list of problems; empty means the test may be stored."""
    problems: list[str] = []
    if test.requirement_id not in valid_ids:
        problems.append(f"unknown requirement id {test.requirement_id}")
    if not re.fullmatch(r"test_[A-Za-z0-9_]+\.py", test.filename):
        problems.append(f"bad filename {test.filename!r}")
    try:
        tree = ast.parse(test.code)
    except SyntaxError as exc:
        return problems + [f"syntax error line {exc.lineno}: {exc.msg}"]

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level:
                problems.append("relative imports are not allowed")
                continue
            mod = node.module or ""
            problems += _check_module(mod, ctx, [a.name for a in node.names])
        elif isinstance(node, ast.Import):
            for alias in node.names:
                problems += _check_module(alias.name, ctx, None)

    tests = [
        n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")
    ]
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name.startswith("Test")]
    for cls in classes:
        tests += [n for n in cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")]
    if not tests:
        problems.append("no test functions found")
    prefix = f"test_{test.requirement_id}_"
    for fn in tests:
        if not fn.name.startswith(prefix):
            problems.append(f"{fn.name} must start with {prefix}")
        if not _has_check(fn):
            problems.append(f"{fn.name} has no assert or pytest.raises")
        for dec in fn.decorator_list:
            text = ast.unparse(dec)
            if "skip" in text or "xfail" in text:
                problems.append(f"{fn.name} must not be skipped or xfail")
    return problems


def _check_module(mod: str, ctx: ValidationContext, names: list[str] | None) -> list[str]:
    top = mod.split(".")[0]
    if top in ALWAYS_OK or top in sys.stdlib_module_names:
        return []
    if mod in ctx.project_modules or top in ctx.project_modules:
        if names and mod in ctx.module_names:
            known = ctx.module_names[mod]
            # submodule imports (from pkg import submodule) are fine too
            missing = [n for n in names if n not in known and f"{mod}.{n}" not in ctx.project_modules and n != "*"]
            if missing:
                return [f"{', '.join(missing)} is not public in {mod}"]
        return []
    if top.lower() in ctx.third_party:
        return []
    return [f"import {mod!r} does not resolve to the project, stdlib or a declared dependency"]


def _has_check(fn: ast.AST) -> bool:
    for node in ast.walk(fn):
        if isinstance(node, ast.Assert):
            return True
        if isinstance(node, ast.Call):
            text = ast.unparse(node.func)
            if text in {"pytest.raises", "pytest.warns", "pytest.approx"}:
                return True
        if isinstance(node, ast.With):
            for item in node.items:
                if "pytest.raises" in ast.unparse(item.context_expr):
                    return True
    return False


def generate_tests(
    llm: LLM,
    requirements: list[Requirement],
    interface: PublicInterface,
    ctx: ValidationContext,
    max_attempts: int = 3,
) -> GeneratedSuite:
    """Generate, validate, regenerate. Requirements without a valid test end up skipped."""
    testable = [r for r in requirements if r.testable]
    skipped: dict[str, str] = {r.id: "requirement marked not testable" for r in requirements if not r.testable}
    valid_ids = {r.id for r in testable}
    accepted: dict[str, list[GeneratedTest]] = {}
    pending = list(testable)
    feedback: str | None = None
    last_problems: dict[str, str] = {}

    for attempt in range(1, max_attempts + 1):
        if not pending:
            break
        try:
            suite = llm.generate_tests(pending, interface, feedback)
        except LLMError as exc:
            log.warning("test generation attempt %d failed: %s", attempt, exc)
            feedback = f"Previous attempt failed: {exc}"
            continue
        problems_by_req: dict[str, list[str]] = {}
        pending_ids = {r.id for r in pending}
        for test in suite.tests:
            if test.requirement_id not in pending_ids:
                continue  # never let a retry disturb requirements that already have good tests
            problems = validate_test(test, ctx, valid_ids)
            if problems:
                problems_by_req.setdefault(test.requirement_id, []).extend(f"{test.filename}: {p}" for p in problems)
            else:
                accepted.setdefault(test.requirement_id, []).append(test)
        for rid, reason in suite.skipped_requirements.items():
            if rid in valid_ids and rid not in accepted:
                skipped[rid] = reason
        # Requirements with any broken test are regenerated in full.
        for rid in problems_by_req:
            accepted.pop(rid, None)
        last_problems = {rid: "; ".join(p) for rid, p in problems_by_req.items()}
        pending = [r for r in pending if r.id in problems_by_req]
        feedback = "\n".join(f"- {p}" for ps in problems_by_req.values() for p in ps) or None

    for rid, reason in last_problems.items():
        if rid not in accepted:
            skipped[rid] = f"generated tests failed validation: {reason}"
    for r in testable:
        if r.id not in accepted and r.id not in skipped:
            skipped[r.id] = "no test generated"

    tests = [t for rid in sorted(accepted, key=_req_sort_key) for t in accepted[rid]]
    _dedupe_filenames(tests)
    return GeneratedSuite(tests=tests, skipped_requirements=skipped)


def _req_sort_key(rid: str):
    m = re.match(r"R(\d+)", rid)
    return (int(m.group(1)) if m else 10**6, rid)


def _dedupe_filenames(tests: list[GeneratedTest]) -> None:
    seen: set[str] = set()
    for t in tests:
        name = t.filename
        n = 2
        while name in seen:
            name = t.filename.replace(".py", f"_{n}.py")
            n += 1
        t.filename = name
        seen.add(name)
