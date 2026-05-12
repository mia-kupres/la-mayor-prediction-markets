"""Tests for Kalshi raw archive normalization."""

from __future__ import annotations

from pathlib import Path

import pyarrow.parquet as pq

from src.common.config import ProjectConfig
from src.common.io import write_jsonl_records
from src.common.schema import (CONTRACTS_SCHEMA, MARKETS_SCHEMA,
                               PRICE_SNAPSHOTS_SCHEMA, TRADES_SCHEMA)
from src.transform.normalize_kalshi import normalize_kalshi


def test_normalize_kalshi_writes_clean_parquet_tables(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw" / "kalshi"
    clean_dir = tmp_path / "clean"
    write_jsonl_records(
        raw_dir / "markets_2026-05-12.jsonl.gz",
        [
            {
                "platform": "kalshi",
                "endpoint": "markets",
                "collection_time_utc": "2026-05-12T13:00:00Z",
                "request": {"path": "/markets"},
                "response": {
                    "markets": [
                        {
                            "ticker": "KXMAYORLA-26-BASS",
                            "event_ticker": "KXMAYORLA-26",
                            "title": "Will Karen Bass win?",
                            "status": "active",
                            "open_time": "2026-05-01T00:00:00Z",
                            "close_time": "2026-06-01T00:00:00Z",
                            "yes_sub_title": "Karen Bass",
                            "rules_primary": "Pays yes if Bass wins.",
                        }
                    ]
                },
            }
        ],
    )
    write_jsonl_records(
        raw_dir / "candlesticks_2026-05-12.jsonl.gz",
        [
            {
                "platform": "kalshi",
                "endpoint": "candlesticks",
                "collection_time_utc": "2026-05-12T13:00:00Z",
                "request": {"path": "/markets/candlesticks"},
                "response": {
                    "candlesticks": {
                        "KXMAYORLA-26-BASS": [
                            {
                                "end_period_ts": 1777593600,
                                "yes_bid": {"close": 45},
                                "yes_ask": {"close": 47},
                                "price": {"close": 46},
                                "volume": 10,
                                "open_interest": 100,
                            }
                        ]
                    }
                },
            }
        ],
    )
    write_jsonl_records(
        raw_dir / "trades_2026-05-12.jsonl.gz",
        [
            {
                "platform": "kalshi",
                "endpoint": "trades",
                "collection_time_utc": "2026-05-12T13:00:00Z",
                "request": {"path": "/markets/trades"},
                "response": {
                    "trades": [
                        {
                            "trade_id": "kalshi-trade-1",
                            "ticker": "KXMAYORLA-26-BASS",
                            "created_time": "2026-05-01T00:01:00Z",
                            "yes_price": 46,
                            "count": 5,
                            "taker_side": "yes",
                        }
                    ]
                },
            }
        ],
    )
    write_jsonl_records(
        raw_dir / "orderbooks_2026-05-12.jsonl.gz",
        [
            {
                "platform": "kalshi",
                "endpoint": "orderbooks",
                "collection_time_utc": "2026-05-12T13:00:00Z",
                "request": {"path": "/markets/KXMAYORLA-26-BASS/orderbook"},
                "response": {"orderbook": {"yes": [[45, 10]], "no": [[54, 10]]}},
            }
        ],
    )
    config = ProjectConfig(
        kalshi={
            "markets": [
                {
                    "candidate": "Karen Bass",
                    "ticker": "KXMAYORLA-26-BASS",
                }
            ]
        }
    )

    frames = normalize_kalshi(raw_dir=raw_dir, clean_dir=clean_dir, config=config)

    assert len(frames["markets"]) == 1
    assert len(frames["contracts"]) == 1
    assert len(frames["price_snapshots"]) == 2
    assert len(frames["trades"]) == 1
    candle = frames["price_snapshots"][
        frames["price_snapshots"]["source_endpoint"] == "candlesticks"
    ].iloc[0]
    assert candle["candidate"] == "Karen Bass"
    assert candle["best_bid"] == 0.45
    assert candle["best_ask"] == 0.47
    assert candle["midpoint"] == 0.46
    assert candle["spread"] == 0.02

    assert pq.read_table(clean_dir / "markets.parquet").schema == MARKETS_SCHEMA
    assert pq.read_table(clean_dir / "contracts.parquet").schema == CONTRACTS_SCHEMA
    assert pq.read_table(clean_dir / "price_snapshots.parquet").schema == PRICE_SNAPSHOTS_SCHEMA
    assert pq.read_table(clean_dir / "trades.parquet").schema == TRADES_SCHEMA
