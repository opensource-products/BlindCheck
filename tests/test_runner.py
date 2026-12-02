from pathlib import Path

from blindcheck.runner import clean_rerun, parse_junit, run_hidden_tests
from blindcheck.schemas import GeneratedSuite, GeneratedTest, Outcome


def project(tmp_path: Path) -> Path:
    (tmp_path / "m.py").write_text("def inc(x):\n    return x + 1\n")
    return tmp_path


def suite(*codes) -> GeneratedSuite:
    return GeneratedSuite(tests=[GeneratedTest(requirement_id=f"R{i}", filename=f"test_bc_R{i}.py", code=c)
                                 for i, c in enumerate(codes, 1)])


def test_pass_fail_and_could_not_verify(tmp_path):
    root = project(tmp_path)
    report = run_hidden_tests(root, suite(
        "from m import inc\n\ndef test_R1_ok():\n    assert inc(1) == 2\n",
        "from m import inc\n\ndef test_R2_bad():\n    assert inc(1) == 3\n",
        "import not_installed_pkg\n\ndef test_R3_env():\n    assert True\n",
        "import pytest\n\n@pytest.fixture\ndef db():\n    raise RuntimeError('no database')\n\n"
        "def test_R4_needs_db(db):\n    assert db\n",
    ), timeout_s=60)
    by_req = {r.requirement_id: r.outcome for r in report.results}
    assert by_req["R1"] == Outcome.PASSED
    assert by_req["R2"] == Outcome.FAILED
    assert by_req["R3"] == Outcome.COULD_NOT_VERIFY  # collection error, never a failure
    assert by_req["R4"] == Outcome.COULD_NOT_VERIFY  # fixture error
    assert not list(root.glob("test_bc_*")), "hidden tests must not be left in the repo"


def test_timeout_is_could_not_verify(tmp_path):
    root = project(tmp_path)
    report = run_hidden_tests(root, suite("import time\n\ndef test_R1_slow():\n    time.sleep(30)\n"), timeout_s=2)
    assert report.error and "timed out" in report.error


def test_clean_rerun_restores_base_tests(tmp_path):
    root = project(tmp_path)
    (root / "tests").mkdir()
    (root / "tests" / "test_m.py").write_text("def test_weakened():\n    assert True\n")
    results, err = clean_rerun(root, {"tests/test_m.py": "from m import inc\n\ndef test_weakened():\n"
                                                         "    assert inc(1) == 99\n"}, timeout_s=60)
    assert err is None
    assert [r.outcome for r in results] == [Outcome.FAILED]
    assert "assert True" in (root / "tests" / "test_m.py").read_text(), "caller's checkout untouched"


def test_parse_junit_maps_requirement_ids():
    xml = """<testsuites><testsuite>
      <testcase classname="test_bc_R1" name="test_R1_a"/>
      <testcase classname="x" name="test_R2_b"><failure message="ModuleNotFoundError: No module named 'y'"/></testcase>
      <testcase classname="x" name="test_R3_c"><skipped message="nope"/></testcase>
    </testsuite></testsuites>"""
    res = parse_junit(xml)
    assert [(r.requirement_id, r.outcome) for r in res] == [
        ("R1", Outcome.PASSED), ("R2", Outcome.COULD_NOT_VERIFY), ("R3", Outcome.COULD_NOT_VERIFY)]
