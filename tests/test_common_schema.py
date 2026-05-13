"""Tests for clean table schema helpers."""

from __future__ import annotations

import pytest

from src.common.schema import get_columns, get_schema, validate_columns


def test_get_columns_for_price_snapshots() -> None:
    columns = get_columns("price_snapshots")

    assert "timestamp_utc" in columns
    assert "platform" in columns
    assert "midpoint" in columns
    assert get_schema("price_snapshots").field("timestamp_utc").type.tz == "UTC"


def test_get_columns_for_lead_lag_outputs() -> None:
    assert "conclusion" in get_columns("lead_lag_summary")
    assert "correlation" in get_columns("lead_lag_correlations")
    assert "p_value" in get_columns("lead_lag_regressions")


def test_get_columns_for_platform_gap_outputs() -> None:
    assert "mean_abs_gap" in get_columns("platform_gap_summary")
    assert "abs_price_gap" in get_columns("platform_gap_timeseries")


def test_validate_columns_reports_missing_columns() -> None:
    with pytest.raises(ValueError, match="missing required columns"):
        validate_columns("markets", ["platform"])


def test_validate_columns_can_reject_extra_columns() -> None:
    columns = get_columns("contracts") + ["extra"]

    with pytest.raises(ValueError, match="unexpected columns"):
        validate_columns("contracts", columns, allow_extra=False)
