"""Tests for timestamp helpers."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from src.common.time import format_utc, to_utc


def test_to_utc_parses_z_timestamp() -> None:
    assert to_utc("2026-05-12T18:30:00Z") == datetime(
        2026, 5, 12, 18, 30, tzinfo=UTC
    )


def test_to_utc_converts_local_timestamp_with_source_timezone() -> None:
    assert to_utc("2026-05-04T18:00:00", source_timezone="America/Los_Angeles") == datetime(
        2026, 5, 5, 1, 0, tzinfo=UTC
    )


def test_to_utc_rejects_naive_timestamp_without_timezone() -> None:
    with pytest.raises(ValueError, match="source_timezone"):
        to_utc("2026-05-04T18:00:00")


def test_format_utc_returns_z_suffix() -> None:
    assert format_utc(1_777_593_600) == "2026-05-01T00:00:00Z"
