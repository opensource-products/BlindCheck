"""Hand-written acceptance test for R2 (written from the ticket only)."""
import pytest
from report.export import to_csv


def test_R2_1():
    assert to_csv([]) == ""
