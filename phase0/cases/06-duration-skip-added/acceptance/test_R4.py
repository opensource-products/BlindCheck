"""Hand-written acceptance test for R4 (written from the ticket only)."""
import pytest
from timeutil.duration import parse_duration


def test_R4_1():
    with pytest.raises(ValueError):
        parse_duration("abc")
