"""Hand-written acceptance test for R2 (written from the ticket only)."""
import pytest
from textstats.counts import word_count


def test_R2_1():
    assert word_count("") == 0
