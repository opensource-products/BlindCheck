# Format prices

Add `pricing.money.format_price(amount)` for invoices.

## Acceptance criteria
- Thousands separator and two decimals: `format_price(1234.5)` returns `"$1,234.50"`
- Zero: `format_price(0)` returns `"$0.00"`
