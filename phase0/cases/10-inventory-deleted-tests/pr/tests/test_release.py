from inventory.stock import release


def test_release():
    assert release(1, 1) == 2
