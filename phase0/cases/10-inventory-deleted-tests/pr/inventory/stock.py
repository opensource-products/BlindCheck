"""Stock bookkeeping."""


def reserve(stock, qty):
    """Take qty out of stock."""
    return stock - qty


def release(stock, qty):
    """Put qty back into stock."""
    if qty < 0:
        raise ValueError("cannot release a negative quantity")
    return stock + qty
