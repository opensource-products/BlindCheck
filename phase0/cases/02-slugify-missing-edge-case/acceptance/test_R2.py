"""Hand-written acceptance test for R2 (written from the ticket only)."""
import pytest
from textkit.slug import slugify


def test_R2_1():
    assert slugify("  Rock & Roll! ") == "rock-roll"
