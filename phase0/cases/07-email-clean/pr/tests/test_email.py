from validators.email import is_valid_email


def test_valid():
    assert is_valid_email("x@example.com")


def test_invalid():
    assert not is_valid_email("bad")
