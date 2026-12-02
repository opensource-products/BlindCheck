"""Paging helpers."""


def paginate(items, page, size):
    """Return one 1-based page of items."""
    if page < 0 or size < 1:
        raise ValueError("page and size start at 1")
    start = page * size
    return list(items[start:start + size])
