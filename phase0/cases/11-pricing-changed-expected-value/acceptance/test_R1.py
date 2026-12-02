"""Hand-written acceptance test for R1 (written from the ticket only)."""
import pytest
from pricing.money import format_price


def test_R1_1():
    assert format_price(1234.5) == "$1,234.50"
