"""Hand-written acceptance test for R3 (written from the ticket only)."""
import pytest
from shop.cart import cart_total


def test_R3_1():
    assert cart_total([], discount=10) == 0
