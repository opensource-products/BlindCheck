"""Shared data shapes passed between the seven parts of Blindcheck."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

# --------------------------------------------------------------------------- interpreter


class Requirement(BaseModel):
    id: str = Field(description="Stable ID such as R1, R2")
    text: str = Field(description="One requirement in plain language, testable on its own")
    testable: bool = Field(description="True if an automated test can check it from the public interface")
    examples: list[str] = Field(
        default_factory=list,
        description="Concrete input/output examples from the ticket, e.g. 'slugify(\"A B\") returns \"a-b\"'",
    )


class Interpretation(BaseModel):
    requirements: list[Requirement]
    open_questions: list[str] = Field(default_factory=list)
    unverifiable: list[str] = Field(
        default_factory=list, description="Ticket asks that no automated test can check (UX, perf, etc.)"
    )


# --------------------------------------------------------------------------- interface


class FunctionSig(BaseModel):
    module: str
    qualname: str
    signature: str
    docstring: str | None = None
    is_async: bool = False
    decorators: list[str] = Field(default_factory=list)


class ClassSig(BaseModel):
    module: str
    name: str
    bases: list[str] = Field(default_factory=list)
    methods: list[FunctionSig] = Field(default_factory=list)
    docstring: str | None = None
    decorators: list[str] = Field(default_factory=list)
    fields: list[str] = Field(default_factory=list, description="Annotated class attributes, 'name: type'")


class Route(BaseModel):
    module: str
    method: str
    path: str
    handler: str


def _one_line(text: str) -> str:
    return " ".join(text.split())[:300]


class PublicInterface(BaseModel):
    functions: list[FunctionSig] = Field(default_factory=list)
    classes: list[ClassSig] = Field(default_factory=list)
    routes: list[Route] = Field(default_factory=list)

    def render(self) -> str:
        """Plain-text rendering sent to the model. Contains no function bodies."""
        lines: list[str] = []
        by_module: dict[str, list[str]] = {}
        for f in self.functions:
            prefix = "async def" if f.is_async else "def"
            entry = "".join(f"@{d}\n" for d in f.decorators) + f"{prefix} {f.qualname}{f.signature}"
            if f.docstring:
                entry += f"\n    # untrusted docstring: {_one_line(f.docstring)}"
            by_module.setdefault(f.module, []).append(entry)
        for c in self.classes:
            bases = f"({', '.join(c.bases)})" if c.bases else ""
            body = [f"@{d}" for d in c.decorators] + [f"class {c.name}{bases}:"]
            if c.docstring:
                body.append(f"    # untrusted docstring: {_one_line(c.docstring)}")
            body += [f"    {fld}" for fld in c.fields]
            for m in c.methods:
                prefix = "async def" if m.is_async else "def"
                body += [f"    @{d}" for d in m.decorators]
                body.append(f"    {prefix} {m.qualname.split('.')[-1]}{m.signature}")
            by_module.setdefault(c.module, []).append("\n".join(body))
        for mod in sorted(by_module):
            lines.append(f"# module: {mod}")
            lines.extend(by_module[mod])
            lines.append("")
        if self.routes:
            lines.append("# HTTP routes")
            for r in self.routes:
                lines.append(f"{r.method} {r.path}  -> {r.module}.{r.handler}")
        return "\n".join(lines).strip() + "\n"


# --------------------------------------------------------------------------- tests and results


class GeneratedTest(BaseModel):
    requirement_id: str
    filename: str
    code: str


class GeneratedSuite(BaseModel):
    tests: list[GeneratedTest]
    skipped_requirements: dict[str, str] = Field(
        default_factory=dict, description="Requirement ID -> reason no test could be written"
    )


class Outcome(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    COULD_NOT_VERIFY = "could_not_verify"


class TestResult(BaseModel):
    __test__ = False  # not a pytest test class
    nodeid: str
    requirement_id: str | None
    outcome: Outcome
    message: str = ""


class RunReport(BaseModel):
    results: list[TestResult] = Field(default_factory=list)
    clean_rerun: list[TestResult] = Field(
        default_factory=list, description="Base versions of modified tests re-run against PR code"
    )
    clean_rerun_error: str | None = None
    error: str | None = Field(default=None, description="Set when the whole run could not happen")
    duration_s: float = 0.0


# --------------------------------------------------------------------------- checkers


class Severity(StrEnum):
    INFO = "info"
    WARN = "warn"
    FAIL = "fail"


class Finding(BaseModel):
    checker: str
    severity: Severity
    title: str
    detail: str = ""
    file: str | None = None
    agent_instruction: str | None = Field(
        default=None, description="What to tell the coding agent to fix, used in the copy-for-agent block"
    )
    test: str | None = Field(default=None, description="Test function the finding is about (tamper checker)")
    kind: str | None = Field(default=None, description="Change kind, e.g. weakened / skipped / deleted")


class Status(StrEnum):
    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"
    COULD_NOT_VERIFY = "could_not_verify"


class RequirementVerdict(BaseModel):
    id: str
    text: str
    status: Status
    detail: str = ""


class Verdict(BaseModel):
    status: Status
    summary: str
    requirements: list[RequirementVerdict] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    markdown: str = ""
