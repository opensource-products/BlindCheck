# Release reserved stock

Add `inventory.stock.release(stock, qty)` to return reserved items to stock.

## Acceptance criteria
- Adds the quantity back: `release(10, 5)` returns `15`
- Negative quantities are rejected: `release(10, -1)` raises `ValueError`
