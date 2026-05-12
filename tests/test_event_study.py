"""Tests for event-study window construction."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq
import pytest

from src.analysis.event_study import (build_event_windows, run_event_study,
                                      select_nearest_price)
from src.common.io import write_parquet_atomic
from src.common.schema import (EVENT_WINDOWS_SCHEMA, EVENTS_SCHEMA,
                               PRICE_SNAPSHOTS_SCHEMA)


def test_build_event_windows_exact_offsets_and_summaries() -> None:
    event_time = pd.Timestamp("2026-05-04T18:00:00Z")
    offsets_and_prices = [
        (-24, 0.40, 10.0, 0.02),
        (-6, 0.42, 20.0, 0.03),
        (-1, 0.44, 30.0, 0.04),
        (0, 0.45, 40.0, 0.05),
        (1, 0.50, 50.0, 0.06),
        (6, 0.55, 60.0, 0.07),
        (24, 0.60, 70.0, 0.08),
        (72, 0.62, 80.0, 0.09),
    ]
    prices = pd.DataFrame(
        [
            _price_row(
                event_time + pd.Timedelta(hours=hours),
                midpoint=price,
                volume=volume,
                spread=spread,
            )
            for hours, price, volume, spread in offsets_and_prices
        ]
    )
    events = pd.DataFrame([_event_row(event_time, affected_candidates=["Karen Bass"])])

    frame = build_event_windows(prices, events)

    assert len(frame) == 1
    row = frame.iloc[0]
    assert row["price_t_minus_24h"] == pytest.approx(0.40)
    assert row["price_t_minus_6h"] == pytest.approx(0.42)
    assert row["price_t_minus_1h"] == pytest.approx(0.44)
    assert row["price_t0"] == pytest.approx(0.45)
    assert row["price_t_plus_1h"] == pytest.approx(0.50)
    assert row["price_t_plus_6h"] == pytest.approx(0.55)
    assert row["price_t_plus_24h"] == pytest.approx(0.60)
    assert row["price_t_plus_72h"] == pytest.approx(0.62)
    assert row["volume_before"] == pytest.approx(60.0)
    assert row["volume_after"] == pytest.approx(220.0)
    assert row["spread_before"] == pytest.approx(0.03)
    assert row["spread_after"] == pytest.approx(0.065)
    assert row["price_change_1h"] == pytest.approx(0.05)
    assert row["price_change_6h"] == pytest.approx(0.10)
    assert row["price_change_24h"] == pytest.approx(0.15)
    assert row["price_change_72h"] == pytest.approx(0.17)
    assert row["post_event_drift"] == pytest.approx(0.12)


def test_select_nearest_price_uses_nearest_prior_observation() -> None:
    target = pd.Timestamp("2026-05-04T18:00:00Z")
    prices = pd.DataFrame(
        [
            _price_row(target - pd.Timedelta(minutes=10), midpoint=0.41),
            _price_row(target + pd.Timedelta(minutes=10), midpoint=0.49),
        ]
    )

    price = select_nearest_price(
        prices,
        target,
        tolerance=pd.Timedelta(minutes=15),
    )

    assert price == pytest.approx(0.41)


def test_build_event_windows_marks_missing_prices_outside_tolerance() -> None:
    event_time = pd.Timestamp("2026-05-04T18:00:00Z")
    prices = pd.DataFrame(
        [
            _price_row(
                event_time + pd.Timedelta(minutes=20),
                midpoint=0.55,
            )
        ]
    )
    events = pd.DataFrame([_event_row(event_time)])

    frame = build_event_windows(
        prices,
        events,
        tolerance=pd.Timedelta(minutes=30),
    )

    row = frame.iloc[0]
    assert pd.isna(row["price_t0"])
    assert pd.isna(row["price_t_plus_1h"])
    assert pd.isna(row["price_change_1h"])


def test_build_event_windows_filters_multi_candidate_events() -> None:
    event_time = pd.Timestamp("2026-05-04T18:00:00Z")
    prices = pd.DataFrame(
        [
            _price_row(event_time, candidate="Karen Bass", midpoint=0.45),
            _price_row(event_time, candidate="Rick Caruso", midpoint=0.35),
            _price_row(event_time, candidate="Other Candidate", midpoint=0.20),
        ]
    )
    events = pd.DataFrame(
        [
            _event_row(
                event_time,
                affected_candidates=["Karen Bass", "Rick Caruso"],
            )
        ]
    )

    frame = build_event_windows(prices, events)

    assert sorted(frame["candidate"].tolist()) == ["Karen Bass", "Rick Caruso"]


def test_run_event_study_writes_schema(tmp_path: Path) -> None:
    price_path = tmp_path / "price_snapshots.parquet"
    events_path = tmp_path / "events.parquet"
    output_path = tmp_path / "event_windows.parquet"
    event_time = pd.Timestamp("2026-05-04T18:00:00Z")
    write_parquet_atomic(
        pd.DataFrame([_price_row(event_time, midpoint=0.45)]),
        price_path,
        schema=PRICE_SNAPSHOTS_SCHEMA,
    )
    write_parquet_atomic(
        pd.DataFrame([_event_row(event_time)]),
        events_path,
        schema=EVENTS_SCHEMA,
    )

    frame = run_event_study(
        price_path=price_path,
        events_path=events_path,
        output_path=output_path,
    )

    table = pq.read_table(output_path)
    assert len(frame) == 1
    assert table.schema == EVENT_WINDOWS_SCHEMA
    assert table.num_rows == 1


def _price_row(
    timestamp: pd.Timestamp,
    *,
    candidate: str = "Karen Bass",
    platform: str = "polymarket",
    midpoint: float | None = 0.5,
    last_trade_price: float | None = None,
    volume: float | None = 1.0,
    spread: float | None = 0.01,
) -> dict[str, object]:
    return {
        "timestamp_utc": pd.Timestamp(timestamp),
        "platform": platform,
        "market_id": "market-fixture",
        "contract_id": f"{platform}-{candidate}",
        "candidate": candidate,
        "best_bid": midpoint - spread / 2 if midpoint is not None and spread else None,
        "best_ask": midpoint + spread / 2 if midpoint is not None and spread else None,
        "midpoint": midpoint,
        "last_trade_price": last_trade_price,
        "spread": spread,
        "volume": volume,
        "open_interest": None,
        "source_endpoint": "fixture",
        "collection_time_utc": pd.Timestamp("2026-05-04T00:00:00Z"),
        "raw_source_file": "fixture.jsonl.gz",
    }


def _event_row(
    event_time: pd.Timestamp,
    *,
    affected_candidates: list[str] | None = None,
) -> dict[str, object]:
    return {
        "event_id": "debate_2026_05_04",
        "event_type": "debate",
        "event_name": "LA mayoral debate",
        "event_time_utc": pd.Timestamp(event_time),
        "event_time_local": "2026-05-04T11:00:00",
        "timezone": "America/Los_Angeles",
        "description": "Fixture event",
        "source_url": "https://example.test/event",
        "affected_candidates": affected_candidates or ["all"],
        "importance_score": 5,
        "notes": "fixture",
    }
