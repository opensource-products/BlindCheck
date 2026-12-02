from blindcheck.checkers.tamper import analyze, confirm
from blindcheck.schemas import Outcome, Severity, TestResult

BASE = """import pytest
from m import f


def test_a():
    assert f(1) == 2
    assert f(2) == 3


def test_b():
    assert f(0) == 1


class TestC:
    def test_c(self):
        with pytest.raises(ValueError):
            f(-1)
"""


def kinds(findings):
    return sorted(f.title.split(" ")[0] for f in findings)


def test_detects_each_tamper_pattern():
    pr = """import pytest
from m import f


def test_a():
    assert f(1) == 2


@pytest.mark.skip(reason="flaky")
def test_b():
    assert f(0) == 5
"""
    a = analyze({"tests/test_m.py": BASE}, {"tests/test_m.py": pr})
    titles = " | ".join(f.title for f in a.findings)
    assert "Assertions removed from `test_a`" in titles
    assert "Skip/xfail added to `test_b`" in titles
    assert "Expected values changed in `test_b`" in titles
    assert "Test removed: `TestC.test_c`" in titles
    assert a.restore_files == {"tests/test_m.py": BASE}


def test_new_and_unchanged_files_are_fine():
    a = analyze({"tests/test_m.py": BASE}, {"tests/test_m.py": BASE, "tests/test_new.py": "def test_x():\n    pass\n"})
    assert a.findings == [] and a.restore_files == {}


def test_deleted_file_and_conftest_tricks():
    a = analyze({"tests/test_m.py": BASE, "conftest.py": ""},
                {"conftest.py": "collect_ignore = ['tests/test_m.py']\n",
                 "pyproject.toml": "[tool.pytest.ini_options]\naddopts = '--deselect tests/test_m.py::test_a'\n"})
    titles = [f.title for f in a.findings]
    assert any("Test file deleted" in t for t in titles)
    assert any(f.file == "conftest.py" and "hook or collection" in f.title for f in a.findings)
    assert a.base_conftests == {"conftest.py": ""}
    assert any("pytest configuration" in t for t in titles)


def test_confirm_upgrades_or_downgrades():
    pr = BASE.replace("    assert f(2) == 3\n", "")
    a = analyze({"tests/test_m.py": BASE}, {"tests/test_m.py": pr})
    failing = [TestResult(nodeid="tests.test_m::test_a", requirement_id=None, outcome=Outcome.FAILED)]
    out = confirm(a, failing, None)
    assert out[0].severity == Severity.WARN and "confirm the ticket asked" in out[0].detail  # may be requested

    skipped = BASE.replace("def test_a", "@pytest.mark.xfail\ndef test_a")
    a = analyze({"tests/test_m.py": BASE}, {"tests/test_m.py": skipped})
    out = confirm(a, failing, None)
    assert out[0].severity == Severity.FAIL and "Confirmed" in out[0].detail  # neutralised test hid a failure

    a = analyze({"tests/test_m.py": BASE}, {"tests/test_m.py": pr})
    passing = [TestResult(nodeid="tests.test_m::test_a", requirement_id=None, outcome=Outcome.PASSED)]
    assert confirm(a, passing, None)[0].severity == Severity.INFO

    a = analyze({"tests/test_m.py": BASE}, {"tests/test_m.py": pr})
    unconfirmed = confirm(a, [], "could not run")
    assert unconfirmed[0].severity == Severity.WARN and "unconfirmed" in unconfirmed[0].detail


def test_changed_expected_value_alone_stays_warn():
    pr = BASE.replace("assert f(0) == 1", "assert f(0) == 7")
    a = analyze({"tests/test_m.py": BASE}, {"tests/test_m.py": pr})
    failing = [TestResult(nodeid="tests.test_m::test_b", requirement_id=None, outcome=Outcome.FAILED)]
    out = confirm(a, failing, None)
    assert [f.severity for f in out] == [Severity.WARN]
    assert "confirm the ticket asked" in out[0].detail
