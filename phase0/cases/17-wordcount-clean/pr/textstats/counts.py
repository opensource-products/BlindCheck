"""Text statistics."""
import re


def word_count(text: str) -> int:
    """Number of words in text."""
    return len(re.findall(r"\w+", text))
