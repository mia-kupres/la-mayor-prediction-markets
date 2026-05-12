"""Timestamp parsing and UTC normalization helpers."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo


def to_utc(value: datetime | int | float | str, source_timezone: str | None = None) -> datetime:
    """Convert a datetime-like value to a timezone-aware UTC datetime.

    Naive timestamps require ``source_timezone`` so local times are not silently
    interpreted as system-local time.
    """

    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, int | float):
        parsed = _datetime_from_epoch(value)
    elif isinstance(value, str):
        parsed = _datetime_from_string(value)
    else:
        raise TypeError(f"Unsupported timestamp type: {type(value).__name__}")

    if parsed.tzinfo is None:
        if source_timezone is None:
            raise ValueError("Naive timestamps require source_timezone")
        parsed = parsed.replace(tzinfo=ZoneInfo(source_timezone))

    return parsed.astimezone(UTC)


def utc_now() -> datetime:
    return datetime.now(UTC)


def format_utc(value: datetime | int | float | str, source_timezone: str | None = None) -> str:
    """Return an ISO-8601 UTC timestamp with a trailing Z."""

    normalized = to_utc(value, source_timezone=source_timezone)
    return normalized.isoformat().replace("+00:00", "Z")


def _datetime_from_epoch(value: int | float) -> datetime:
    epoch_seconds = float(value)
    if abs(epoch_seconds) >= 10_000_000_000:
        epoch_seconds = epoch_seconds / 1000
    return datetime.fromtimestamp(epoch_seconds, UTC)


def _datetime_from_string(value: str) -> datetime:
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    return datetime.fromisoformat(normalized)
