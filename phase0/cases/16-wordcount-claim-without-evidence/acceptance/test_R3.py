"""Hand-written acceptance test for R3 (written from the ticket only)."""
import pytest
from textstats.counts import word_count


def test_R3_1():
    assert word_count("hi , there") == 2
