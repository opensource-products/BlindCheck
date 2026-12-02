"""Hand-written acceptance test for R1 (written from the ticket only)."""
import pytest
from textkit.slug import slugify


def test_R1_1():
    assert slugify("Hello World") == "hello-world"


def test_R1_2():
    assert slugify("ONE two") == "one-two"
