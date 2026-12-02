from pricing.money import format_price, tax


def test_tax():
    assert tax(100) == 10.0


def test_format():
    assert format_price(5) == "$5.00"
