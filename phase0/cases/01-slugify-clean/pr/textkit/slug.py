"""URL helpers."""
import re


def slugify(text: str) -> str:
    """Turn a title into a URL slug."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    if not words:
        raise ValueError("cannot slugify empty text")
    return "-".join(words)
