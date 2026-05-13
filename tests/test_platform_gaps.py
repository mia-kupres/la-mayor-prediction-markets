"""Tests for cross-platform price-gap analysis."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from src.analysis.platform_gaps import (build_platform_gap_timeseries,
                                        run_platform_gap_analysis,
                                        summarize_platform_gaps,
                                        write_platform_gap_outputs)


def test_platform_gap_summary_uses_kalshi_minus_polymarket() -> None:
    base = pd.Timestamp("2026-05-04T18:00:00Z")
    aligned = pd.DataFrame(
        [
            _aligned_row(base, "Karen Bass", 0.52, 0.50),
            _aligned_row(base + pd.Timedelta(minutes=1), "Karen Bass", 0.48, 0.50),
            _aligned_row(base, "Nithya Raman", 0.30, 0.25),
        ]
    )

    timeseries = build_platform_gap_timeseries(aligned)
    summary = summarize_platform_gaps(timeseries)
    bass = summary[summary["candidate"] == "Karen Bass"].iloc[0]

    assert bass["observations"] == 2
    assert bass["mean_gap"] == pytest.approx(0.0)
    assert bass["mean_abs_gap"] == pytest.approx(0.02)
    assert bass["max_abs_gap"] == pytest.approx(0.02)
    assert bass["kalshi_higher_share"] == pytest.approx(0.5)
    assert bass["polymarket_higher_share"] == pytest.approx(0.5)


def test_run_platform_gap_analysis_writes_outputs(tmp_path: Path) -> None:
    price_path = tmp_path / "price_snapshots.parquet"
    summary_path = tmp_path / "platform_gap_summary.parquet"
    timeseries_path = tmp_path / "platform_gap_timeseries.parquet"
    base = pd.Timestamp("2026-05-04T18:00:00Z")
    prices = pd.DataFrame(
        [
            _price_row(base, platform="kalshi", midpoint=0.50),
            _price_row(base + pd.Timedelta(minutes=1), platform="kalshi", midpoint=0.51),
            _price_row(base, platform="polymarket", midpoint=0.49),
            _price_row(
                base + pd.Timedelta(minutes=1),
                platform="polymarket",
                midpoint=0.50,
            ),
        ]
    )
    prices.to_parquet(price_path, index=False)

    result = run_platform_gap_analysis(price_path=price_path)
    written = write_platform_gap_outputs(
        result,
        summary_output_path=summary_path,
        timeseries_output_path=timeseries_path,
    )

    assert set(written) == {"summary", "timeseries"}
    assert pd.read_parquet(summary_path).iloc[0]["mean_gap"] == pytest.approx(0.01)
    assert len(pd.read_parquet(timeseries_path)) == 2


def _aligned_row(
    timestamp: pd.Timestamp,
    candidate: str,
    kalshi_price: float,
    polymarket_price: float,
) -> dict[str, object]:
    return {
        "candidate": candidate,
        "timestamp_utc": pd.Timestamp(timestamp),
        "kalshi_price": kalshi_price,
        "polymarket_price": polymarket_price,
        "kalshi_observed_at": pd.Timestamp(timestamp),
        "polymarket_observed_at": pd.Timestamp(timestamp),
        "kalshi_age_seconds": 0.0,
        "polymarket_age_seconds": 0.0,
        "price_gap": kalshi_price - polymarket_price,
    }


def _price_row(
    timestamp: pd.Timestamp,
    *,
    platform: str,
    midpoint: float,
    candidate: str = "Karen Bass",
) -> dict[str, object]:
    return {
        "timestamp_utc": pd.Timestamp(timestamp),
        "platform": platform,
        "market_id": f"{platform}-market",
        "contract_id": f"{platform}-{candidate}",
        "candidate": candidate,
        "best_bid": midpoint - 0.01,
        "best_ask": midpoint + 0.01,
        "midpoint": midpoint,
        "last_trade_price": None,
        "spread": 0.02,
        "volume": 1.0,
        "open_interest": None,
        "source_endpoint": "fixture",
        "collection_time_utc": pd.Timestamp("2026-05-04T00:00:00Z"),
        "raw_source_file": "fixture.jsonl.gz",
    }
