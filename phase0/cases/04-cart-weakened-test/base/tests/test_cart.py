import pytest

from shop.cart import cart_total


def test_sum():
    assert cart_total([("a", 1.5, 2), ("b", 1.0, 1)]) == 4.0


def test_negative_quantity():
    with pytest.raises(ValueError):
        cart_total([("a", 1.0, -2)])
    assert cart_total([("a", 1.0, 0)]) == 0
