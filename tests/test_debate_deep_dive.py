"""Tests for the May 6 debate narrative figure exporter."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.analysis.debate_deep_dive import (DEFAULT_EVENT_ID,
                                           export_debate_deep_dive_figure,
                                           load_debate_deep_dive_data)


def test_debate_deep_dive_loads_window_and_exports_png(tmp_path: Path) -> None:
    event_start = pd.Timestamp("2026-05-07T00:00:00Z")
    candidates = ("Karen Bass", "Nithya Raman", "Spencer Pratt")
    price_path = tmp_path / "price_snapshots.parquet"
    events_path = tmp_path / "events.parquet"
    output_path = tmp_path / "may_6_debate_deep_dive.png"

    prices = []
    for candidate in candidates:
        prices.extend(
            [
                _price_row(
                    event_start - pd.Timedelta(hours=1),
                    candidate=candidate,
                    platform="kalshi",
                    midpoint=0.40,
                ),
                _price_row(
                    event_start,
                    candidate=candidate,
                    platform="kalshi",
                    midpoint=0.42,
                ),
                _price_row(
                    event_start + pd.Timedelta(hours=1),
                    candidate=candidate,
                    platform="kalshi",
                    midpoint=0.45,
                ),
                _price_row(
                    event_start - pd.Timedelta(hours=1),
                    candidate=candidate,
                    platform="polymarket",
                    midpoint=0.39,
                ),
                _price_row(
                    event_start,
                    candidate=candidate,
                    platform="polymarket",
                    midpoint=0.41,
                ),
                _price_row(
                    event_start + pd.Timedelta(hours=1),
                    candidate=candidate,
                    platform="polymarket",
                    midpoint=0.44,
                ),
            ]
        )
    pd.DataFrame(prices).to_parquet(price_path, index=False)
    pd.DataFrame(
        [
            {
                "event_id": DEFAULT_EVENT_ID,
                "event_type": "debate",
                "event_name": "NBC4 and Telemundo 52 Los Angeles mayoral debate",
                "event_time_utc": event_start,
                "event_time_local": "2026-05-06T17:00:00",
                "timezone": "America/Los_Angeles",
                "description": "fixture",
                "source_url": "https://example.test",
                "affected_candidates": list(candidates),
                "importance_score": 5,
                "notes": "fixture",
            }
        ]
    ).to_parquet(events_path, index=False)

    data = load_debate_deep_dive_data(
        price_path=price_path,
        events_path=events_path,
        event_windows_path=tmp_path / "missing_event_windows.parquet",
        lead_lag_summary_path=tmp_path / "missing_lead_lag_summary.parquet",
        candidates=candidates,
        pre_window=pd.Timedelta(hours=2),
        post_window=pd.Timedelta(hours=2),
    )
    written = export_debate_deep_dive_figure(data, output_path)

    assert written == output_path
    assert output_path.exists()
    assert output_path.stat().st_size > 0
    assert set(data.aligned_window["candidate"]) == set(candidates)


def _price_row(
    timestamp: pd.Timestamp,
    *,
    candidate: str,
    platform: str,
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
        "volume": None,
        "open_interest": None,
        "source_endpoint": "fixture",
        "collection_time_utc": pd.Timestamp("2026-05-07T00:00:00Z"),
        "raw_source_file": "fixture.jsonl.gz",
    }
