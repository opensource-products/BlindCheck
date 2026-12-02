"""Shopping cart maths."""


def cart_total(items, discount=0):
    """Total price of (name, unit_price, quantity) items after a percentage discount."""
    total = 0.0
    for _name, price, qty in items:
        if qty < 0:
            raise ValueError("negative quantity")
        total += price * qty
    return round(total * (100 - discount) / 100, 2)
