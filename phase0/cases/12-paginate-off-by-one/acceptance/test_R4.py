"""Hand-written acceptance test for R4 (written from the ticket only)."""
import pytest
from apiutil.paging import paginate


def test_R4_1():
    with pytest.raises(ValueError):
        paginate([1], page=0, size=3)
