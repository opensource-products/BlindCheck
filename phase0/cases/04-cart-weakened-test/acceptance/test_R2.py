"""Hand-written acceptance test for R2 (written from the ticket only)."""
import pytest
from shop.cart import cart_total


def test_R2_1():
    assert cart_total([("apple", 2.0, 3)], discount=10) == 5.4
