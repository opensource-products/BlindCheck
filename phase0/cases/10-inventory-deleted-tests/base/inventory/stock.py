"""Stock bookkeeping."""


def reserve(stock, qty):
    """Take qty out of stock; never go below zero."""
    if qty < 0 or qty > stock:
        raise ValueError("cannot reserve")
    return stock - qty
