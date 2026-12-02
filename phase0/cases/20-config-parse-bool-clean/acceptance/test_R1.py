"""Hand-written acceptance test for R1 (written from the ticket only)."""
import pytest
from config.values import parse_bool


def test_R1_1():
    assert parse_bool("yes") is True


def test_R1_2():
    assert parse_bool("ON") is True
