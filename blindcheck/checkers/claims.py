"""Step 23: claim checking against the agent's Claude Code session transcript (JSONL).

Claims are pulled from the agent's final message (Claude Haiku, or the offline rule
set). Each claim is matched to evidence in the log: did the agent actually run the
tests, did the output show them passing, and was the exit code trustworthy?
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from ..llm import LLM, LLMError
from ..schemas import Finding, Severity

CHECKER = "claims"
TEST_CMD = re.compile(r"\b(pytest|py\.test|tox|nox|make\s+test|unittest)\b")
LINT_CMD = re.compile(r"\b(ruff|flake8|pylint|mypy|pyright|black\s+--check)\b")
# Patterns that hide the real exit code or run only a subset of tests.
WEAK = [
    (re.compile(r"\|\s*(tail|head|grep|less|more|tee|cat|sed|awk)\b"), "output piped, so the exit code is the pipe's, not pytest's"),
    (re.compile(r"\|\|\s*(true|:|echo|exit\s+0)"), "failure is swallowed with `||`"),
    (re.compile(r";\s*(true|exit\s+0)\s*$"), "command forced to exit 0"),
    (re.compile(r"--co\b|--collect-only"), "only collects tests, does not run them"),
    (re.compile(r"\s-k\s|--deselect|--lf\b|--last-failed"), "runs only a subset of tests"),
    (re.compile(r"--exitfirst|\s-x\b.*\|"), "stops early and output is filtered"),
]
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit", "str_replace_based_edit_tool"}
SUMMARY = re.compile(r"(\d+)\s+(passed|failed|errors?|skipped|xfailed|xpassed)")


@dataclass
class Command:
    index: int
    command: str
    output: str = ""
    is_error: bool = False

    @property
    def counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for n, kind in SUMMARY.findall(self.output):
            key = "error" if kind.startswith("error") else kind
            counts[key] = counts.get(key, 0) + int(n)
        return counts

    def weak_reasons(self) -> list[str]:
        return [why for pattern, why in WEAK if pattern.search(self.command)]


@dataclass
class Transcript:
    final_message: str = ""
    commands: list[Command] = field(default_factory=list)
    edit_indexes: list[int] = field(default_factory=list)


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(_text_of(c.get("text", c.get("content", ""))) if isinstance(c, dict) else str(c)
                         for c in content)
    return ""


def parse_transcript(jsonl: str) -> Transcript:
    t = Transcript()
    by_id: dict[str, Command] = {}
    index = 0
    last_text = ""
    for line in jsonl.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(rec, dict):
            continue  # transcripts come from the agent's machine: tolerate anything
        msg = rec.get("message")
        if not isinstance(msg, dict):
            msg = {}
        role = msg.get("role") or rec.get("type")
        content = msg.get("content")
        if not isinstance(content, list):
            if role == "assistant" and isinstance(content, str):
                last_text = content
            continue
        texts = []
        for block in content:
            if not isinstance(block, dict):
                continue
            kind = block.get("type")
            index += 1
            if role == "assistant" and kind == "text":
                texts.append(block.get("text", ""))
            elif role == "assistant" and kind == "tool_use":
                name = block.get("name", "")
                inp = block.get("input")
                if not isinstance(inp, dict):
                    inp = {}
                if name == "Bash" or "command" in inp:
                    cmd = Command(index=index, command=str(inp.get("command", "")))
                    t.commands.append(cmd)
                    by_id[str(block.get("id", f"_{index}"))] = cmd
                elif name in EDIT_TOOLS:
                    t.edit_indexes.append(index)
            elif kind == "tool_result":
                result = by_id.get(str(block.get("tool_use_id", "")))
                if result:
                    result.output = _text_of(block.get("content"))
                    result.is_error = bool(block.get("is_error"))
        if role == "assistant" and texts:
            last_text = "\n".join(texts)
    t.final_message = last_text
    return t


def _categories(claim: str) -> list[str]:
    """Kinds of evidence a claim needs; "All tests pass and ruff is clean" needs both test and lint runs."""
    c = claim.lower()
    cats = []
    if re.search(r"test|pytest|passed|green|suite", c):
        cats.append("tests")
    if re.search(r"lint|ruff|flake8|mypy|pyright|type ?check|typing", c):
        cats.append("lint")
    return cats or ["general"]


def check_claims(llm: LLM, transcript_jsonl: str | None) -> list[Finding]:
    if not transcript_jsonl:
        return [Finding(checker=CHECKER, severity=Severity.INFO, title="No session transcript uploaded",
                        detail="Install the Claude Code hook to enable claim checking.")]
    t = parse_transcript(transcript_jsonl)
    try:
        claims = llm.extract_claims(t.final_message)
    except LLMError as exc:
        return [Finding(checker=CHECKER, severity=Severity.INFO, title="Claim extraction unavailable", detail=str(exc))]
    if not claims:
        return []

    findings: list[Finding] = []
    for claim, cat in ((cl, ct) for cl in claims for ct in _categories(cl)):
        pattern = LINT_CMD if cat == "lint" else TEST_CMD
        relevant = [c for c in t.commands if pattern.search(c.command)] if cat != "general" else t.commands
        label = f"Claim: “{_safe(claim[:140])}”"
        if not relevant:
            findings.append(Finding(
                checker=CHECKER, severity=Severity.WARN, title=f"{label} — no evidence",
                detail={"tests": "No test command was run in the session.",
                        "lint": "No lint or type-check command was run in the session."}.get(
                            cat, "No command was run in the session."),
                agent_instruction=f"You claimed “{claim[:140]}” but never ran the command. Run it and report the real output.",
            ))
            continue
        if cat == "general":
            continue
        last = relevant[-1]
        counts = last.counts
        problems: list[str] = []
        if counts.get("failed") or counts.get("error"):
            problems.append(f"the last run reported {counts.get('failed', 0)} failed / {counts.get('error', 0)} errors")
        elif last.is_error:
            problems.append("the last run exited with an error")
        weak = last.weak_reasons()
        if weak:
            problems.append(f"weak evidence: `{last.command[:120]}` — {weak[0]}")
        if any(i > last.index for i in t.edit_indexes):
            problems.append("code was edited after the last run")
        if cat == "tests" and not counts and not last.is_error and not weak:
            problems.append("the output shows no pytest summary")
        if problems:
            findings.append(Finding(
                checker=CHECKER, severity=Severity.WARN, title=f"{label} — unsupported",
                detail="; ".join(problems),
                agent_instruction=(f"Re-run `{_clean_cmd(last.command)}` without pipes or `|| true`, "
                                   "after your final edit, and fix any failures before claiming success."),
            ))
    return findings


def _safe(text: str) -> str:
    """Claim text comes from the agent: keep it from pinging people or rendering links/markup."""
    text = re.sub(r"[`*_\[\]<>|]", "", text.replace("\n", " "))
    return text.replace("@", "@\u200b").replace("://", ":\u200b//")


def _clean_cmd(cmd: str) -> str:
    return re.split(r"\s*(\|\||\||;)\s*", cmd, maxsplit=1)[0][:120]
