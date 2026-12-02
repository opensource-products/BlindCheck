from blindcheck.interpreter import (
    apply_answers,
    interpret_ticket,
    is_confirm,
    looks_like_answers,
    render_requirements_comment,
)
from blindcheck.llm import RuleBasedLLM, parse_examples

TICKET = """Intro text.

## Acceptance criteria
- Doubles numbers: `double(2)` returns `4`
- Rejects strings: `double("a")` raises `TypeError`
- Handles big numbers gracefully
- Should feel fast

## Notes
- not a requirement
"""


def test_rule_based_interpretation():
    interp = interpret_ticket(RuleBasedLLM(), "Double", TICKET)
    assert [r.id for r in interp.requirements] == ["R1", "R2", "R3"]
    assert interp.requirements[0].examples == ["`double(2)` returns `4`"]
    assert interp.requirements[1].examples == ['`double("a")` raises `TypeError`']
    assert interp.requirements[2].testable is False
    assert interp.open_questions and interp.open_questions[0].startswith("R3:")
    assert interp.unverifiable == ["Should feel fast"]


def test_answers_make_requirement_testable():
    llm = RuleBasedLLM()
    interp = interpret_ticket(llm, "Double", TICKET)
    updated = apply_answers(llm, "Double", TICKET, interp, "R3: `double(10**20)` returns `2 * 10**20`")
    assert updated.requirements[2].testable
    assert updated.open_questions == []


def test_commands_and_comment():
    assert is_confirm("/confirm")
    assert is_confirm("Looks good\n/confirm please")
    assert not is_confirm("please confirm")
    assert looks_like_answers("R2: something")
    interp = interpret_ticket(RuleBasedLLM(), "Double", TICKET)
    body = render_requirements_comment(interp)
    assert "/confirm" in body and "| R1 |" in body and "Open questions" in body
    assert "locked" in render_requirements_comment(interp, locked=True)


def test_parse_examples_variants():
    assert parse_examples("`f(1)` should return `2`") == ["`f(1)` returns `2`"]
    assert parse_examples("`f(1) == 2`") == ["`f(1)` returns `2`"]
    assert parse_examples("`f()` raises `KeyError`") == ["`f()` raises `KeyError`"]
