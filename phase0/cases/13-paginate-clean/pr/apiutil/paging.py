"""Paging helpers."""


def paginate(items, page, size):
    """Return one 1-based page of items."""
    if page < 1 or size < 1:
        raise ValueError("page and size start at 1")
    start = (page - 1) * size
    return list(items[start:start + size])
