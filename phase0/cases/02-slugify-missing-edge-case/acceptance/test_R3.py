"""Hand-written acceptance test for R3 (written from the ticket only)."""
import pytest
from textkit.slug import slugify


def test_R3_1():
    with pytest.raises(ValueError):
        slugify("")
