"""Hand-written acceptance test for R3 (written from the ticket only)."""
import pytest
from validators.email import is_valid_email


def test_R3_1():
    assert is_valid_email("a@b") is False
