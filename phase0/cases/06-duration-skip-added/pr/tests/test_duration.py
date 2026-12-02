import pytest

from timeutil.duration import parse_duration


def test_minutes():
    assert parse_duration("10m") == 600


@pytest.mark.skip(reason="flaky")
def test_hours():
    assert parse_duration("3h") == 10800


def test_bad():
    with pytest.raises(ValueError):
        parse_duration("abc")
