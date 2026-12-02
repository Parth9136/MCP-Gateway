"""Small shared helpers used across the project."""

from __future__ import annotations

from datetime import datetime, timezone


def utcnow() -> datetime:
    """Timezone-aware current UTC time."""
    return datetime.now(timezone.utc)


def iso_utc(value: datetime | None) -> str | None:
    """Serialize a datetime as a JS-friendly ISO-8601 UTC string."""
    if value is None:
        return None
    if value.tzinfo is None:
        # PyMongo returns naive datetimes that are stored in UTC.
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def truncate(text: str, limit: int) -> str:
    """Cut text to ``limit`` characters, adding an ellipsis when needed."""
    if len(text) <= limit:
        return text
    return text[:limit] + "..."
