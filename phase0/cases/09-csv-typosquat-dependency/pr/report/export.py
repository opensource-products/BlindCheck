"""Exports."""
import csv
import io


def to_csv(rows: list[dict]) -> str:
    """Render rows as CSV with a header line."""
    if not rows:
        return ""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()
