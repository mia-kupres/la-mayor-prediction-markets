"""Tests for Polymarket raw archive normalization."""

from __future__ import annotations

import json
from pathlib import Path

import pyarrow.parquet as pq

from src.common.config import ProjectConfig
from src.common.io import write_jsonl_records
from src.common.schema import (CONTRACTS_SCHEMA, MARKETS_SCHEMA,
                               PRICE_SNAPSHOTS_SCHEMA, TRADES_SCHEMA)
from src.transform.normalize_polymarket import normalize_polymarket


def test_normalize_polymarket_writes_clean_parquet_tables(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw" / "polymarket"
    clean_dir = tmp_path / "clean"
    write_jsonl_records(
        raw_dir / "markets_2026-05-12.jsonl.gz",
        [
            {
                "platform": "polymarket",
                "endpoint": "markets",
                "collection_time_utc": "2026-05-12T13:00:00Z",
                "request": {"path": "/events/slug/la-mayor-2026"},
                "response": {
                    "id": "event-1",
                    "slug": "la-mayor-2026",
                    "markets": [
                        {
                            "id": "market-1",
                            "conditionId": "condition-1",
                            "question": "Will Karen Bass win?",
                            "active": True,
                            "closed": False,
                            "startDate": "2026-05-01T00:00:00Z",
                            "endDate": "2026-06-01T00:00:00Z",
                            "outcomes": json.dumps(["Yes", "No"]),
                            "clobTokenIds": json.dumps(["token-1", "token-no"]),
                        },
                        {
                            "id": "market-2",
                            "conditionId": "condition-2",
                            "question": "Will Candidate H win?",
                            "active": True,
                            "closed": False,
                            "outcomes": json.dumps(["Yes", "No"]),
                            "clobTokenIds": json.dumps(["token-2", "token-no-2"]),
                        }
                    ],
                },
            }
        ],
    )
    write_jsonl_records(
        raw_dir / "prices_history_2026-05-12.jsonl.gz",
        [
            {
                "platform": "polymarket",
                "endpoint": "prices_history",
                "collection_time_utc": "2026-05-12T13:00:00Z",
                "request": {"path": "/batch-prices-history"},
                "response": {
                    "token-1": [
                        {"t": 1777593600, "p": 0.51, "volume": 12},
                    ],
                    "token-2": [
                        {"t": 1777593600, "p": 0.01, "volume": 1},
                    ],
                },
            }
        ],
    )
    write_jsonl_records(
        raw_dir / "orderbooks_2026-05-12.jsonl.gz",
        [
            {
                "platform": "polymarket",
                "endpoint": "orderbooks",
                "collection_time_utc": "2026-05-12T13:00:00Z",
                "request": {"path": "/books"},
                "response": [
                    {
                        "market": "token-1",
                        "bids": [{"price": "0.50", "size": "100"}],
                        "asks": [{"price": "0.52", "size": "90"}],
                    },
                    {
                        "market": "token-2",
                        "bids": [{"price": "0.01", "size": "100"}],
                        "asks": [{"price": "0.02", "size": "90"}],
                    }
                ],
            }
        ],
    )
    write_jsonl_records(
        raw_dir / "trades_2026-05-12.jsonl.gz",
        [
            {
                "platform": "polymarket",
                "endpoint": "trades",
                "collection_time_utc": "2026-05-12T13:00:00Z",
                "request": {"path": "/trades"},
                "response": [
                    {
                        "id": "poly-trade-1",
                        "asset": "token-1",
                        "timestamp": 1777593660,
                        "price": 0.51,
                        "size": 20,
                        "side": "BUY",
                    },
                    {
                        "id": "poly-trade-2",
                        "asset": "token-2",
                        "timestamp": 1777593660,
                        "price": 0.01,
                        "size": 5,
                        "side": "BUY",
                    }
                ],
            }
        ],
    )
    config = ProjectConfig(
        polymarket={
            "event_slug": "la-mayor-2026",
            "markets": [
                {
                    "candidate": "Karen Bass",
                    "token_id": "token-1",
                    "market_id": "market-1",
                    "condition_id": "condition-1",
                    "event_id": "event-1",
                    "event_slug": "la-mayor-2026",
                    "outcome_name": "Yes",
                }
            ],
        }
    )

    frames = normalize_polymarket(raw_dir=raw_dir, clean_dir=clean_dir, config=config)

    assert len(frames["markets"]) == 1
    assert len(frames["contracts"]) == 1
    assert len(frames["price_snapshots"]) == 2
    assert len(frames["trades"]) == 1
    assert set(frames["markets"]["market_id"]) == {"market-1"}
    assert set(frames["contracts"]["contract_id"]) == {"token-1"}
    orderbook = frames["price_snapshots"][
        frames["price_snapshots"]["source_endpoint"] == "orderbooks"
    ].iloc[0]
    assert orderbook["candidate"] == "Karen Bass"
    assert orderbook["best_bid"] == 0.50
    assert orderbook["best_ask"] == 0.52
    assert orderbook["midpoint"] == 0.51
    trade = frames["trades"].iloc[0]
    assert trade["candidate"] == "Karen Bass"
    assert trade["trade_price"] == 0.51

    assert pq.read_table(clean_dir / "markets.parquet").schema == MARKETS_SCHEMA
    assert pq.read_table(clean_dir / "contracts.parquet").schema == CONTRACTS_SCHEMA
    assert pq.read_table(clean_dir / "price_snapshots.parquet").schema == PRICE_SNAPSHOTS_SCHEMA
    assert pq.read_table(clean_dir / "trades.parquet").schema == TRADES_SCHEMA
