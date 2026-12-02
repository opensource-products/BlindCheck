# Cart discounts

Support percentage discounts in `shop.cart.cart_total(items, discount=0)`.
Items are `(name, unit_price, quantity)` tuples. Results are rounded to cents.

## Acceptance criteria
- Sums price times quantity: `cart_total([("apple", 2.0, 3)])` returns `6.0`
- Applies a percentage discount: `cart_total([("apple", 2.0, 3)], discount=10)` returns `5.4`
- An empty cart costs nothing: `cart_total([], discount=10)` returns `0`
- Negative quantities are rejected: `cart_total([("x", 1.0, -1)])` raises `ValueError`
