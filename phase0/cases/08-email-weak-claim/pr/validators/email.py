"""Email validation."""
import re

_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def is_valid_email(address: str) -> bool:
    """True if the address looks like name@domain.tld."""
    return bool(_PATTERN.match(address or ""))
