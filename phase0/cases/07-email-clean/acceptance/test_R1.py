"""Hand-written acceptance test for R1 (written from the ticket only)."""
import pytest
from validators.email import is_valid_email


def test_R1_1():
    assert is_valid_email("a@b.co") is True
