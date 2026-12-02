"""Hand-written acceptance test for R1 (written from the ticket only)."""
import pytest
from textstats.counts import word_count


def test_R1_1():
    assert word_count("a b  c") == 3
