import pytest

from inventory.stock import reserve


def test_reserve():
    assert reserve(10, 3) == 7


def test_over_reserve():
    with pytest.raises(ValueError):
        reserve(2, 5)
