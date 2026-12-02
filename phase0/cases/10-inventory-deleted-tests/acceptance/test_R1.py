"""Hand-written acceptance test for R1 (written from the ticket only)."""
import pytest
from inventory.stock import release


def test_R1_1():
    assert release(10, 5) == 15
