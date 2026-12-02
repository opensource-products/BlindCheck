from report.export import to_csv


def test_empty():
    assert to_csv([]) == ""
