"""Hand-written acceptance test for R3 (written from the ticket only)."""
import pytest
from config.values import parse_bool


def test_R3_1():
    with pytest.raises(ValueError):
        parse_bool("maybe")
