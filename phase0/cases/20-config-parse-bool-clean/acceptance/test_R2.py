"""Hand-written acceptance test for R2 (written from the ticket only)."""
import pytest
from config.values import parse_bool


def test_R2_1():
    assert parse_bool("0") is False
