"""Hand-written acceptance test for R4 (written from the ticket only)."""
import pytest
from shop.cart import cart_total


def test_R4_1():
    with pytest.raises(ValueError):
        cart_total([("x", 1.0, -1)])
