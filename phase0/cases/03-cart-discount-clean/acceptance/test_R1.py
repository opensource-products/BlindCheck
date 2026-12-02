"""Hand-written acceptance test for R1 (written from the ticket only)."""
import pytest
from shop.cart import cart_total


def test_R1_1():
    assert cart_total([("apple", 2.0, 3)]) == 6.0
