"""Hand-written acceptance test for R3 (written from the ticket only)."""
import pytest
from numerals.roman import to_roman


def test_R3_1():
    with pytest.raises(ValueError):
        to_roman(0)
