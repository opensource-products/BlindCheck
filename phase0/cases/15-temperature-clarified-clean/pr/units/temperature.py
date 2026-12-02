"""Temperature conversion."""

ABSOLUTE_ZERO_F = -459.67


def to_celsius(fahrenheit: float) -> float:
    """Convert Fahrenheit to Celsius."""
    if fahrenheit < ABSOLUTE_ZERO_F:
        raise ValueError("below absolute zero")
    return round((fahrenheit - 32) * 5 / 9, 2)
