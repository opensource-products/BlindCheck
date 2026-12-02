"""Hand-written acceptance test for R1 (written from the ticket only)."""
import pytest
from numerals.roman import to_roman


def test_R1_1():
    assert to_roman(4) == "IV"
