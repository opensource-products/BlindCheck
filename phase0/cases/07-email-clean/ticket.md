# Email validation

Add `validators.email.is_valid_email(address)` for the signup form.

## Acceptance criteria
- Accepts a normal address: `is_valid_email("a@b.co")` returns `True`
- Rejects text without an @: `is_valid_email("no-at-sign")` returns `False`
- Rejects domains without a dot: `is_valid_email("a@b")` returns `False`
