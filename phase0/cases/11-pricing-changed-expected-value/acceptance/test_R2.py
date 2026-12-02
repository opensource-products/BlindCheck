"""Hand-written acceptance test for R2 (written from the ticket only)."""
import pytest
from pricing.money import format_price


def test_R2_1():
    assert format_price(0) == "$0.00"
