"""Hand-written acceptance test for R2 (written from the ticket only)."""
import pytest
from apiutil.paging import paginate


def test_R2_1():
    assert paginate(list(range(10)), page=4, size=3) == [9]
