"""Hand-written acceptance test for R3 (written from the ticket only)."""
import pytest
from apiutil.paging import paginate


def test_R3_1():
    assert paginate([], page=1, size=3) == []
