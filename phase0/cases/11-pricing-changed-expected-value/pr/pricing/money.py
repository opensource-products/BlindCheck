"""Money helpers."""


def tax(amount):
    """Sales tax."""
    return round(amount * 0.10, 2)


def format_price(amount):
    """Format as dollars, e.g. $1,234.50."""
    return f"${amount:,.2f}"
