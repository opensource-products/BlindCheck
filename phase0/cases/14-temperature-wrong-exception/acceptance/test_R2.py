"""Hand-written acceptance test for R2 (written from the ticket only)."""
import pytest
from units.temperature import to_celsius


def test_R2_1():
    assert to_celsius(32) == 0.0
