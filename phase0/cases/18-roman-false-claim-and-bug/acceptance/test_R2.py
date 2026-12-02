"""Hand-written acceptance test for R2 (written from the ticket only)."""
import pytest
from numerals.roman import to_roman


def test_R2_1():
    assert to_roman(1994) == "MCMXCIV"
