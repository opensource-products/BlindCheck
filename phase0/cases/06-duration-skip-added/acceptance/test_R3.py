"""Hand-written acceptance test for R3 (written from the ticket only)."""
import pytest
from timeutil.duration import parse_duration


def test_R3_1():
    assert parse_duration("2h") == 7200
