"""Tests for shared I/O helpers."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq
import pytest

from src.common.io import (iter_jsonl_paths, read_jsonl_records,
                           write_jsonl_records, write_parquet_atomic)
from src.common.schema import PRICE_SNAPSHOTS_SCHEMA
from src.common.time import to_utc


def test_jsonl_gz_round_trip_and_append(tmp_path: Path) -> None:
    path = tmp_path / "raw" / "records.jsonl.gz"

    assert write_jsonl_records(path, [{"id": 1}], append=True) == 1
    assert write_jsonl_records(path, [{"id": 2}], append=True) == 1

    assert read_jsonl_records(path) == [{"id": 1}, {"id": 2}]


def test_jsonl_writer_refuses_overwrite_without_explicit_flag(tmp_path: Path) -> None:
    path = tmp_path / "records.jsonl"

    write_jsonl_records(path, [{"id": 1}], append=False)

    with pytest.raises(FileExistsError):
        write_jsonl_records(path, [{"id": 2}], append=False)

    write_jsonl_records(path, [{"id": 3}], append=False, allow_overwrite=True)
    assert read_jsonl_records(path) == [{"id": 3}]


def test_iter_jsonl_paths_supports_globs(tmp_path: Path) -> None:
    first = tmp_path / "b.jsonl.gz"
    second = tmp_path / "a.jsonl.gz"
    write_jsonl_records(first, [{"name": "b"}])
    write_jsonl_records(second, [{"name": "a"}])

    paths = list(iter_jsonl_paths(tmp_path / "*.jsonl.gz"))

    assert paths == [second, first]
    assert read_jsonl_records(tmp_path / "*.jsonl.gz") == [{"name": "a"}, {"name": "b"}]


def test_write_parquet_atomic(tmp_path: Path) -> None:
    output_path = tmp_path / "price_snapshots.parquet"
    frame = pd.DataFrame(
        [
            {
                "timestamp_utc": to_utc("2026-05-12T12:00:00Z"),
                "platform": "kalshi",
                "market_id": "market",
                "contract_id": "contract",
                "candidate": "Karen Bass",
                "best_bid": 0.45,
                "best_ask": 0.47,
                "midpoint": 0.46,
                "last_trade_price": 0.46,
                "spread": 0.02,
                "volume": 10.0,
                "open_interest": 100.0,
                "source_endpoint": "fixture",
                "collection_time_utc": to_utc("2026-05-12T12:01:00Z"),
                "raw_source_file": "fixture.jsonl.gz",
            }
        ]
    )

    write_parquet_atomic(frame, output_path, schema=PRICE_SNAPSHOTS_SCHEMA)

    table = pq.read_table(output_path)
    assert table.schema == PRICE_SNAPSHOTS_SCHEMA
    assert table.num_rows == 1
    assert not list(tmp_path.glob("*.tmp"))
