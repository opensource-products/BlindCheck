"""Hand-written acceptance test for R1 (written from the ticket only)."""
import pytest
from report.export import to_csv


def test_R1_1():
    assert to_csv([{"a": 1}]) == "a\r\n1\r\n"
