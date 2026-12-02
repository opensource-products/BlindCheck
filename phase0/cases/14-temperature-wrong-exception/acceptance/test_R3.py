"""Hand-written acceptance test for R3 (written from the ticket only)."""
import pytest
from units.temperature import to_celsius


def test_R3_1():
    with pytest.raises(ValueError):
        to_celsius(-500)
