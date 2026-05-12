"""Tests for shared transform output helpers."""

from __future__ import annotations

from pathlib import Path

import pyarrow.parquet as pq

from src.transform.common import frame_for_schema, write_platform_clean_tables


def test_write_platform_clean_tables_preserves_other_platform_rows(tmp_path: Path) -> None:
    kalshi_markets = frame_for_schema(
        [
            {
                "platform": "kalshi",
                "market_id": "kalshi-market",
                "event_id": "kalshi-event",
                "market_title": "Kalshi market",
            }
        ],
        "markets",
    )
    polymarket_markets = frame_for_schema(
        [
            {
                "platform": "polymarket",
                "market_id": "polymarket-market",
                "event_id": "polymarket-event",
                "market_title": "Polymarket market",
            }
        ],
        "markets",
    )

    write_platform_clean_tables(
        platform="kalshi",
        clean_dir=tmp_path,
        tables={"markets": kalshi_markets},
    )
    write_platform_clean_tables(
        platform="polymarket",
        clean_dir=tmp_path,
        tables={"markets": polymarket_markets},
    )

    table = pq.read_table(tmp_path / "markets.parquet").to_pandas()

    assert set(table["platform"]) == {"kalshi", "polymarket"}
    assert set(table["market_id"]) == {"kalshi-market", "polymarket-market"}
