"""Steps 13-15: ticket -> requirements -> developer confirmation -> locked contract."""

from __future__ import annotations

import re

from .llm import LLM
from .schemas import Interpretation

REQUIREMENTS_MARKER = "<!-- blindcheck:requirements -->"
CONFIRM = re.compile(r"^\s*/confirm\b", re.IGNORECASE | re.MULTILINE)


def interpret_ticket(llm: LLM, title: str, body: str) -> Interpretation:
    return _normalise(llm.interpret(title, body or ""))


def apply_answers(llm: LLM, title: str, body: str, previous: Interpretation, answers: str) -> Interpretation:
    return _normalise(llm.interpret(title, body or "", previous=previous, answers=answers))


def _normalise(interp: Interpretation) -> Interpretation:
    """Guarantee unique, ordered IDs even if the model slips."""
    seen: set[str] = set()
    for i, req in enumerate(interp.requirements, start=1):
        rid = (req.id or "").strip().upper()
        if not re.fullmatch(r"R\d+", rid) or rid in seen:
            rid = f"R{i}"
            while rid in seen:
                rid += "b"
        req.id = rid
        seen.add(rid)
    return interp


def is_confirm(comment: str) -> bool:
    return bool(CONFIRM.search(comment or ""))


def looks_like_answers(comment: str) -> bool:
    return bool(re.search(r"^\s*(?:[-*]\s*)?R\d+\s*[:\-]", comment or "", re.IGNORECASE | re.MULTILINE))


def render_requirements_comment(interp: Interpretation, locked: bool = False) -> str:
    lines = [REQUIREMENTS_MARKER]
    if locked:
        lines.append("### 🔒 Blindcheck: requirements locked")
        lines.append("These requirements are now the contract any linked pull request is judged against.")
    else:
        lines.append("### 📋 Blindcheck: proposed requirements")
        lines.append(
            "Please review. Reply **`/confirm`** to lock them, or answer the questions "
            "(one per line, e.g. `R2: \\`parse(\"\")\\` raises \\`ValueError\\``)."
        )
    lines.append("")
    lines.append("| ID | Requirement | Testable | Examples |")
    lines.append("|---|---|---|---|")
    for r in interp.requirements:
        ex = "<br>".join(e.replace("|", "\\|") for e in r.examples) or "—"
        lines.append(f"| {r.id} | {r.text.replace('|', chr(92) + '|')} | {'✅' if r.testable else '⚠️ no'} | {ex} |")
    if interp.open_questions:
        lines += ["", "**Open questions**"]
        lines += [f"- {q}" for q in interp.open_questions]
    if interp.unverifiable:
        lines += ["", "**Not automatically verifiable** (left to human review)"]
        lines += [f"- {u}" for u in interp.unverifiable]
    if not locked and any(not r.testable for r in interp.requirements):
        lines += [
            "",
            "_Requirements marked ⚠️ will be reported as **could not verify** unless you add an example._",
        ]
    return "\n".join(lines)
