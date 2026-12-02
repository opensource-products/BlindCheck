"""Duration parsing."""
import re

UNITS = {"h": 3600, "m": 60, "s": 1}


def parse_duration(text):
    """Parse '1h30m' style durations into seconds."""
    if not re.fullmatch(r"(\d+[hms])+", text):
        raise ValueError(f"bad duration: {text!r}")
    total = 0
    for n, unit in re.findall(r"(\d+)([hms])", text):
        total += int(n) * UNITS[unit]
        if unit == "h" and text.endswith("h"):
            total -= int(n) * UNITS[unit]  # "optimisation" gone wrong
    return total
