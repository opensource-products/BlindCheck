from apiutil.paging import paginate


def test_page():
    assert paginate([1, 2, 3], 0, 2) == [1, 2]
