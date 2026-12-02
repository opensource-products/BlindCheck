"""Hand-written acceptance test for R1 (written from the ticket only)."""
import pytest
from timeutil.duration import parse_duration


def test_R1_1():
    assert parse_duration("1h30m") == 5400
