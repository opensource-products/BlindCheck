"""Hand-written acceptance test for R2 (written from the ticket only)."""
import pytest
from timeutil.duration import parse_duration


def test_R2_1():
    assert parse_duration("45s") == 45
