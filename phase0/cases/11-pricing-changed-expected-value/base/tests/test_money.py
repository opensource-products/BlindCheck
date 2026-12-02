from pricing.money import tax


def test_tax():
    assert tax(100) == 8.0
