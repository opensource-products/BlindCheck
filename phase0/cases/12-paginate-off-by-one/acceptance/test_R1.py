"""Hand-written acceptance test for R1 (written from the ticket only)."""
import pytest
from apiutil.paging import paginate


def test_R1_1():
    assert paginate(list(range(10)), page=1, size=3) == [0, 1, 2]
