from textstats.counts import word_count


def test_wc():
    assert word_count("x y") == 2
