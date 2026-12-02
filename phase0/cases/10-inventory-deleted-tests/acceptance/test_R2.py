"""Hand-written acceptance test for R2 (written from the ticket only)."""
import pytest
from inventory.stock import release


def test_R2_1():
    with pytest.raises(ValueError):
        release(10, -1)
