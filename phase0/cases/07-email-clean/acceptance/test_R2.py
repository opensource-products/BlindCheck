"""Hand-written acceptance test for R2 (written from the ticket only)."""
import pytest
from validators.email import is_valid_email


def test_R2_1():
    assert is_valid_email("no-at-sign") is False
