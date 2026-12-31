"""Timestamp normalisation. The session store mixes SQLite (``2025-01-02 03:04:05``) and ISO
(``2025-01-02T03:04:05.123Z``) formats, so everything is converted to one ISO UTC form."""

from __future__ import annotations

from datetime import UTC, datetime


def normalize_ts(value: object) -> str:
    """Return ``YYYY-MM-DDTHH:MM:SSZ`` or ``""`` if the value cannot be parsed.

    Naive timestamps are assumed to be UTC (an assumption; see the milestone 1 notes).
    """
    if not isinstance(value, str) or not value.strip():
        return ""
    text = value.strip().replace(" ", "T", 1)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return ""
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
