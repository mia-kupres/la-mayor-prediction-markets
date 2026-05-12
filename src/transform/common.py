"""Shared helpers for raw-to-clean normalization."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from src.common.io import (iter_jsonl_paths, iter_jsonl_records,
                           write_parquet_atomic)
from src.common.schema import get_columns, get_schema
from src.common.time import to_utc

RAW_PATTERNS = ("*.json", "*.json.gz", "*.jsonl", "*.jsonl.gz")


def has_raw_archives(raw_dir: Path) -> bool:
    if not raw_dir.exists():
        return False

    for pattern in RAW_PATTERNS:
        if next(raw_dir.glob(pattern), None) is not None:
            return True

    return False


def iter_raw_records(raw_dir: Path) -> Iterator[tuple[Path, dict[str, Any]]]:
    patterns = [raw_dir / pattern for pattern in RAW_PATTERNS]
    for path in iter_jsonl_paths(patterns):
        for record in iter_jsonl_records(path):
            yield path, record


def frame_for_schema(rows: list[dict[str, Any]], table_name: str) -> pd.DataFrame:
    columns = get_columns(table_name)
    if not rows:
        return pd.DataFrame(columns=columns)

    frame = pd.DataFrame(rows)
    for column in columns:
        if column not in frame.columns:
            frame[column] = None
    return frame[columns]


def empty_table(table_name: str) -> pa.Table:
    return pa.Table.from_pylist([], schema=get_schema(table_name))


def dedupe_frame(frame: pd.DataFrame, subset: list[str]) -> pd.DataFrame:
    if frame.empty:
        return frame
    return frame.drop_duplicates(subset=subset, keep="last").reset_index(drop=True)


def write_platform_clean_tables(
    *,
    platform: str,
    clean_dir: Path,
    tables: dict[str, pd.DataFrame],
) -> dict[str, Path]:
    """Merge platform-specific rows into shared clean Parquet table outputs."""

    clean_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}
    for table_name, platform_frame in tables.items():
        output_path = clean_dir / f"{table_name}.parquet"
        existing_frame = read_clean_table(output_path, table_name)
        if not existing_frame.empty and "platform" in existing_frame.columns:
            existing_frame = existing_frame[existing_frame["platform"] != platform]

        merged = pd.concat([existing_frame, platform_frame], ignore_index=True)
        merged = frame_for_schema(merged.to_dict("records"), table_name)
        merged = dedupe_frame(merged, dedupe_subset_for_table(table_name))

        if merged.empty:
            write_parquet_atomic(empty_table(table_name), output_path)
        else:
            write_parquet_atomic(merged, output_path, schema=get_schema(table_name))
        written[table_name] = output_path
    return written


def read_clean_table(path: Path, table_name: str) -> pd.DataFrame:
    if not path.exists() or path.stat().st_size == 0:
        return frame_for_schema([], table_name)
    try:
        table = pq.read_table(path)
    except pa.ArrowInvalid:
        return frame_for_schema([], table_name)
    return frame_for_schema(table.to_pandas().to_dict("records"), table_name)


def dedupe_subset_for_table(table_name: str) -> list[str]:
    return {
        "markets": ["platform", "market_id"],
        "contracts": ["platform", "contract_id"],
        "price_snapshots": ["platform", "contract_id", "timestamp_utc", "source_endpoint"],
        "trades": ["platform", "trade_id"],
    }[table_name]


def parse_optional_utc(value: Any) -> pd.Timestamp | None:
    if value in (None, ""):
        return None
    try:
        return pd.Timestamp(to_utc(value))
    except (TypeError, ValueError):
        return None


def parse_price(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        price = float(value)
    except (TypeError, ValueError):
        return None
    if abs(price) > 1:
        return price / 100
    return price


def parse_number(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def first_present(payload: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in payload and payload[key] not in (None, ""):
            return payload[key]
    return None


def list_from_payload(payload: Any, *keys: str) -> list[Any]:
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        return []
    for key in keys:
        value = payload.get(key)
        if isinstance(value, list):
            return value
    return []


def source_file(path: Path) -> str:
    return path.as_posix()
