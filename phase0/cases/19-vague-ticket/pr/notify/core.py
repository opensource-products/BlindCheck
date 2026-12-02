"""Notifications."""


def build_digest(events: list[str]) -> str:
    """Join a day's events into one digest message."""
    return "\n".join(sorted(set(events)))


def mute(muted: set, conversation_id: str) -> set:
    """Return a new mute set including conversation_id."""
    return muted | {conversation_id}
