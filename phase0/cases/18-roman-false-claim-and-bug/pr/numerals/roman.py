"""Roman numerals."""

_TABLE = [(1000, "M"), (500, "D"), (100, "C"), (50, "L"), (10, "X"), (5, "V"), (1, "I")]


def to_roman(n: int) -> str:
    """Convert a positive integer to Roman numerals."""
    if n <= 0:
        raise ValueError("Roman numerals start at 1")
    out = ""
    for value, letter in _TABLE:
        while n >= value:
            out += letter
            n -= value
    return out
