"""Tests for cross-platform lead-lag analysis."""

from __future__ import annotations

import random

import pandas as pd
import pytest

from src.analysis.lead_lag import (InsufficientObservationsError,
                                   align_platform_prices, build_lagged_returns,
                                   compute_cross_correlations,
                                   fit_lagged_regression,
                                   run_lagged_regressions,
                                   run_lead_lag_analysis, summarize_lead_lag,
                                   write_lead_lag_outputs)


def test_align_platform_prices_respects_forward_fill_limit() -> None:
    base = pd.Timestamp("2026-05-04T18:00:00Z")
    prices = pd.DataFrame(
        [
            _price_row(base, platform="kalshi", midpoint=0.50),
            _price_row(base + pd.Timedelta(minutes=2), platform="kalshi", midpoint=0.52),
            _price_row(base, platform="polymarket", midpoint=0.49),
        ]
    )

    aligned = align_platform_prices(
        prices,
        tolerance=pd.Timedelta(minutes=1),
    )

    assert len(aligned) == 3
    assert aligned.iloc[0]["price_gap"] == pytest.approx(0.01)
    assert aligned.iloc[1]["polymarket_price"] == pytest.approx(0.49)
    assert aligned.iloc[1]["polymarket_age_seconds"] == pytest.approx(60.0)
    assert pd.isna(aligned.iloc[2]["polymarket_price"])
    assert aligned.iloc[2]["kalshi_price"] == pytest.approx(0.52)


def test_align_platform_prices_filters_candidates() -> None:
    base = pd.Timestamp("2026-05-04T18:00:00Z")
    prices = pd.DataFrame(
        [
            _price_row(base, platform="kalshi", candidate="Karen Bass", midpoint=0.50),
            _price_row(base, platform="polymarket", candidate="Karen Bass", midpoint=0.49),
            _price_row(base, platform="kalshi", candidate="Rick Caruso", midpoint=0.40),
            _price_row(base, platform="polymarket", candidate="Rick Caruso", midpoint=0.41),
        ]
    )

    aligned = align_platform_prices(prices, candidates=["Karen Bass"])

    assert aligned["candidate"].unique().tolist() == ["Karen Bass"]


def test_build_lagged_returns_does_not_leak_between_candidates() -> None:
    base = pd.Timestamp("2026-05-04T18:00:00Z")
    aligned = pd.DataFrame(
        [
            _aligned_row(base, "Karen Bass", 0.50, 0.49),
            _aligned_row(base + pd.Timedelta(minutes=1), "Karen Bass", 0.51, 0.50),
            _aligned_row(base + pd.Timedelta(minutes=2), "Karen Bass", 0.53, 0.52),
            _aligned_row(base, "Rick Caruso", 0.40, 0.41),
            _aligned_row(base + pd.Timedelta(minutes=1), "Rick Caruso", 0.42, 0.43),
        ]
    )

    lagged = build_lagged_returns(aligned, max_lag_minutes=1)
    bass = lagged[lagged["candidate"] == "Karen Bass"].reset_index(drop=True)
    caruso = lagged[lagged["candidate"] == "Rick Caruso"].reset_index(drop=True)

    assert bass.loc[2, "kalshi_return"] == pytest.approx(0.02)
    assert bass.loc[2, "kalshi_return_lag_1"] == pytest.approx(0.01)
    assert pd.isna(caruso.loc[0, "kalshi_return_lag_1"])


def test_default_alignment_preserves_returns_for_ten_minute_price_history() -> None:
    base = pd.Timestamp("2026-05-04T18:00:00Z")
    prices = pd.DataFrame(
        [
            _price_row(base, platform="kalshi", midpoint=0.50),
            _price_row(base + pd.Timedelta(minutes=10), platform="kalshi", midpoint=0.52),
            _price_row(base, platform="polymarket", midpoint=0.49),
            _price_row(
                base + pd.Timedelta(minutes=10),
                platform="polymarket",
                midpoint=0.51,
            ),
        ]
    )

    aligned = align_platform_prices(prices)
    lagged = build_lagged_returns(aligned, max_lag_minutes=1)
    minute_10 = lagged[lagged["timestamp_utc"] == base + pd.Timedelta(minutes=10)]

    assert minute_10.iloc[0]["kalshi_return"] == pytest.approx(0.02)
    assert minute_10.iloc[0]["polymarket_return"] == pytest.approx(0.02)


def test_compute_cross_correlations_detects_kalshi_lead() -> None:
    aligned = _kalshi_leads_fixture()

    correlations = compute_cross_correlations(
        aligned,
        lags=range(-3, 4),
        min_observations=20,
    )
    best = correlations.dropna(subset=["correlation"]).sort_values(
        "correlation",
        key=lambda series: series.abs(),
        ascending=False,
    ).iloc[0]

    assert best["lag_minutes"] == 1
    assert best["lead_platform"] == "kalshi"
    assert best["correlation"] > 0.99


def test_lagged_regression_reports_insufficient_observations() -> None:
    base = pd.Timestamp("2026-05-04T18:00:00Z")
    aligned = pd.DataFrame(
        [
            _aligned_row(base, "Karen Bass", 0.50, 0.49),
            _aligned_row(base + pd.Timedelta(minutes=1), "Karen Bass", 0.51, 0.50),
            _aligned_row(base + pd.Timedelta(minutes=2), "Karen Bass", 0.52, 0.51),
        ]
    )
    lagged = build_lagged_returns(aligned, max_lag_minutes=1)

    with pytest.raises(InsufficientObservationsError, match="at least 20"):
        fit_lagged_regression(
            lagged,
            candidate="Karen Bass",
            direction="kalshi_leads",
            max_lag_minutes=1,
            min_observations=20,
        )

    results, models = run_lagged_regressions(
        aligned,
        max_lag_minutes=1,
        min_observations=20,
    )

    assert models == {}
    assert set(results["status"]) == {"insufficient_observations"}
    assert results["error"].str.contains("at least 20").all()


def test_summary_identifies_kalshi_leading_evidence() -> None:
    aligned = _kalshi_leads_fixture()
    correlations = compute_cross_correlations(
        aligned,
        lags=range(-3, 4),
        min_observations=20,
    )
    regression_results, models = run_lagged_regressions(
        aligned,
        max_lag_minutes=1,
        min_observations=20,
    )

    summary = summarize_lead_lag(correlations, regression_results)

    assert ("Karen Bass", "kalshi_leads") in models
    assert summary.iloc[0]["candidate"] == "Karen Bass"
    assert summary.iloc[0]["conclusion"] == "kalshi_leads"
    assert summary.iloc[0]["best_lag_minutes"] == 1


def test_write_lead_lag_outputs_persists_parquet_tables(tmp_path) -> None:
    price_path = tmp_path / "price_snapshots.parquet"
    summary_path = tmp_path / "lead_lag_summary.parquet"
    correlations_path = tmp_path / "lead_lag_correlations.parquet"
    regressions_path = tmp_path / "lead_lag_regressions.parquet"
    prices = pd.DataFrame(
        [
            _price_row(
                row["timestamp_utc"],
                platform="kalshi",
                midpoint=row["kalshi_price"],
            )
            for row in _kalshi_leads_fixture().to_dict("records")
        ]
        + [
            _price_row(
                row["timestamp_utc"],
                platform="polymarket",
                midpoint=row["polymarket_price"],
            )
            for row in _kalshi_leads_fixture().to_dict("records")
        ]
    )
    prices.to_parquet(price_path, index=False)

    result = run_lead_lag_analysis(
        price_path=price_path,
        max_lag_minutes=1,
        min_observations=20,
    )
    written = write_lead_lag_outputs(
        result,
        summary_output_path=summary_path,
        correlations_output_path=correlations_path,
        regressions_output_path=regressions_path,
    )

    assert set(written) == {"summary", "correlations", "regressions"}
    assert pd.read_parquet(summary_path).iloc[0]["conclusion"] == "kalshi_leads"
    assert len(pd.read_parquet(correlations_path)) == 3
    assert not pd.read_parquet(regressions_path).empty


def _price_row(
    timestamp: pd.Timestamp,
    *,
    platform: str,
    candidate: str = "Karen Bass",
    midpoint: float,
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


def _kalshi_leads_fixture() -> pd.DataFrame:
    random_generator = random.Random(20260512)
    base = pd.Timestamp("2026-05-04T18:00:00Z")
    kalshi_returns = [random_generator.uniform(-0.01, 0.01) for _ in range(80)]
    polymarket_returns = [0.0, *kalshi_returns[:-1]]
    kalshi_price = 0.50
    polymarket_price = 0.49
    rows = []
    for minute, (kalshi_return, polymarket_return) in enumerate(
        zip(kalshi_returns, polymarket_returns, strict=True)
    ):
        kalshi_price += kalshi_return
        polymarket_price += polymarket_return
        rows.append(
            _aligned_row(
                base + pd.Timedelta(minutes=minute),
                "Karen Bass",
                kalshi_price,
                polymarket_price,
            )
        )
    return pd.DataFrame(rows)
