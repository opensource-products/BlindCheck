from pathlib import Path

from blindcheck.interface import extract_interface
from blindcheck.llm import LLMError, RuleBasedLLM
from blindcheck.schemas import GeneratedSuite, GeneratedTest, Requirement
from blindcheck.testgen import build_context, generate_tests, validate_test


def make_project(tmp_path: Path) -> Path:
    (tmp_path / "calc").mkdir()
    (tmp_path / "calc" / "__init__.py").write_text("")
    (tmp_path / "calc" / "ops.py").write_text("def double(x):\n    return x * 2\n")
    (tmp_path / "requirements.txt").write_text("requests\n")
    return tmp_path


REQS = [Requirement(id="R1", text="doubles", testable=True, examples=["`double(2)` returns `4`"]),
        Requirement(id="R2", text="vague", testable=False)]


def test_rule_based_generation_and_validation(tmp_path):
    root = make_project(tmp_path)
    iface = extract_interface(root)
    ctx = build_context(root, iface)
    suite = generate_tests(RuleBasedLLM(), REQS, iface, ctx)
    assert [t.requirement_id for t in suite.tests] == ["R1"]
    assert "from calc.ops import double" in suite.tests[0].code
    assert "R2" in suite.skipped_requirements


def test_validator_rejects_broken_tests(tmp_path):
    root = make_project(tmp_path)
    iface = extract_interface(root)
    ctx = build_context(root, iface)
    ok = GeneratedTest(requirement_id="R1", filename="test_bc_R1.py",
                       code="import requests\nfrom calc.ops import double\n\ndef test_R1_a():\n    assert double(1) == 2\n")
    assert validate_test(ok, ctx, {"R1"}) == []
    cases = {
        "syntax": "def test_R1_a(:\n",
        "unknown import": "from nowhere import x\n\ndef test_R1_a():\n    assert x\n",
        "private name": "from calc.ops import secret\n\ndef test_R1_a():\n    assert secret\n",
        "no assert": "from calc.ops import double\n\ndef test_R1_a():\n    double(1)\n",
        "bad name": "from calc.ops import double\n\ndef test_other():\n    assert double(1)\n",
        "skip": "import pytest\nfrom calc.ops import double\n\n@pytest.mark.skip\ndef test_R1_a():\n    assert double(1)\n",
    }
    for label, code in cases.items():
        problems = validate_test(GeneratedTest(requirement_id="R1", filename="test_bc_R1.py", code=code), ctx, {"R1"})
        assert problems, label


class FlakyLLM(RuleBasedLLM):
    """First answer is broken, second is fixed: exercises the regenerate loop (step 18)."""

    def __init__(self):
        self.calls = []

    def generate_tests(self, requirements, interface, feedback=None):
        self.calls.append(feedback)
        if len(self.calls) == 1:
            return GeneratedSuite(tests=[GeneratedTest(requirement_id="R1", filename="test_bc_R1.py",
                                                       code="from calc.ops import nope\n\ndef test_R1_x():\n    assert nope\n")])
        return super().generate_tests(requirements, interface, feedback)


def test_regenerates_broken_tests_with_feedback(tmp_path):
    root = make_project(tmp_path)
    iface = extract_interface(root)
    llm = FlakyLLM()
    suite = generate_tests(llm, REQS[:1], iface, build_context(root, iface))
    assert len(llm.calls) == 2 and "nope" in llm.calls[1]
    assert [t.requirement_id for t in suite.tests] == ["R1"]


class AlwaysBroken(RuleBasedLLM):
    def generate_tests(self, requirements, interface, feedback=None):
        return GeneratedSuite(tests=[GeneratedTest(requirement_id="R1", filename="test_bc_R1.py", code="x = (")])


class Erroring(RuleBasedLLM):
    def generate_tests(self, requirements, interface, feedback=None):
        raise LLMError("boom")


def test_gives_up_into_could_not_verify(tmp_path):
    root = make_project(tmp_path)
    iface = extract_interface(root)
    ctx = build_context(root, iface)
    suite = generate_tests(AlwaysBroken(), REQS[:1], iface, ctx, max_attempts=2)
    assert suite.tests == [] and "failed validation" in suite.skipped_requirements["R1"]
    suite = generate_tests(Erroring(), REQS[:1], iface, ctx, max_attempts=2)
    assert suite.tests == [] and suite.skipped_requirements["R1"] == "no test generated"
