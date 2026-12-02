"""Golden-file (snapshot) assertions for user-facing output.

The verdict comment, finding texts and requirement comments are the product, so their exact wording is pinned.
After an intended change, regenerate with `UPDATE_GOLDEN=1 pytest tests/test_golden.py` and review the diff.
"""
import json
import os
from pathlib import Path

GOLDEN = Path(__file__).parent / "golden"


def assert_golden(name: str, actual) -> None:
    text = actual if isinstance(actual, str) else json.dumps(actual, indent=2, sort_keys=True, ensure_ascii=False)
    path = GOLDEN / name
    if os.environ.get("UPDATE_GOLDEN") == "1" or not path.exists():
        path.write_text(text + ("" if text.endswith("\n") else "\n"), encoding="utf-8")
        if os.environ.get("UPDATE_GOLDEN") != "1":
            raise AssertionError(f"golden file {name} was missing and has been created; review and commit it")
        return
    expected = path.read_text(encoding="utf-8")
    assert text + ("" if text.endswith("\n") else "\n") == expected, (
        f"output differs from tests/golden/{name}; if intended, rerun with UPDATE_GOLDEN=1 and review the diff")
