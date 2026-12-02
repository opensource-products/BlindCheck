"""The Phase 0 dataset doubles as a regression suite: every case must keep its expected verdict."""
from pathlib import Path

import pytest

from blindcheck.local import evaluate_case, list_cases, write_results

CASES = list_cases(Path(__file__).resolve().parent.parent / "phase0" / "cases")


def test_there_are_twenty_cases():
    assert len(CASES) == 20


@pytest.mark.parametrize("mode", ["auto", "concierge"])
def test_every_case_matches_expected(mode, tmp_path):
    results = [evaluate_case(c, mode=mode) for c in CASES]
    mismatches = {r.name: (r.meta["expected"], r.verdict.status.value)
                  for r in results if r.meta["expected"] != r.verdict.status.value}
    assert mismatches == {}
    csv_path = write_results(results, tmp_path)
    assert csv_path.read_text().count("\n") == 21
    assert "False alarms (correct PR marked fail): **0/9**" in (tmp_path / "summary.md").read_text()
