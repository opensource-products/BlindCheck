"""Hand-written acceptance test for R1 (written from the ticket only)."""
import pytest
from units.temperature import to_celsius


def test_R1_1():
    assert to_celsius(212) == 100.0
