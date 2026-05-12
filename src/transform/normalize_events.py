"""Normalize campaign event metadata into events.parquet."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pandas as pd
import pyarrow as pa
import yaml
from pydantic import ValidationError

from src.common.config import (DEFAULT_CONFIG_PATH, DEFAULT_EVENTS_PATH,
                               DEFAULT_EVENTS_SOURCE_PATH, EventMetadataConfig,
                               ProjectConfig, load_project_config)
from src.common.io import write_parquet_atomic
from src.common.logging import configure_logging, get_logger
from src.common.schema import EVENTS_SCHEMA
from src.common.time import to_utc
from src.transform.common import dedupe_frame, frame_for_schema

LOGGER = get_logger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Normalize campaign events to Parquet.")
    parser.add_argument("--config-path", default=str(DEFAULT_CONFIG_PATH))
    parser.add_argument(
        "--events-source",
        help="Optional YAML event source. Defaults to config events.source_yaml.",
    )
    parser.add_argument(
        "--output-path",
        help="Output Parquet path. Defaults to config events.source_file.",
    )
    return parser


def normalize_events(
    *,
    config: ProjectConfig,
    events_source: Path | None = None,
    output_path: Path | None = None,
) -> pd.DataFrame:
    """Normalize campaign events from YAML/config into events.parquet."""

    source_path = events_source or config.events.source_yaml or DEFAULT_EVENTS_SOURCE_PATH
    destination = output_path or config.events.source_file or DEFAULT_EVENTS_PATH
    events = [*config.events.items, *load_event_source(source_path)]
    rows = [_event_row(event) for event in events]
    frame = frame_for_schema(rows, "events")
    validate_event_frame(frame)
    frame = dedupe_frame(frame, ["event_id"])

    table = pa.Table.from_pandas(frame, schema=EVENTS_SCHEMA, preserve_index=False)
    write_parquet_atomic(table, destination)
    return frame


def load_event_source(path: Path) -> list[EventMetadataConfig]:
    """Load event metadata from YAML.

    Supported shapes:
    - top-level list of event mappings
    - mapping with an ``events`` list
    - empty/missing file, which yields no events
    """

    if not path.exists() or path.stat().st_size == 0:
        return []

    with path.open("r", encoding="utf-8") as file:
        payload = yaml.safe_load(file)

    if payload in (None, ""):
        return []
    if isinstance(payload, dict):
        events_payload = payload.get("events", [])
    elif isinstance(payload, list):
        events_payload = payload
    else:
        raise ValueError(f"Expected event list or events mapping in {path}")

    if not isinstance(events_payload, list):
        raise ValueError(f"Expected 'events' to be a list in {path}")

    events: list[EventMetadataConfig] = []
    for index, event_payload in enumerate(events_payload, start=1):
        if not isinstance(event_payload, dict):
            raise ValueError(f"Event #{index} in {path} is not a mapping")
        try:
            events.append(EventMetadataConfig.model_validate(event_payload))
        except ValidationError as error:
            raise ValueError(f"Invalid event #{index} in {path}: {error}") from error
    return events


def validate_event_frame(frame: pd.DataFrame) -> None:
    if frame.empty:
        return

    duplicated = frame["event_id"][frame["event_id"].duplicated()].unique()
    if len(duplicated) > 0:
        duplicate_text = ", ".join(sorted(str(value) for value in duplicated))
        raise ValueError(f"Duplicate event_id values: {duplicate_text}")

    scores = pd.to_numeric(frame["importance_score"], errors="coerce")
    invalid_scores = frame[scores.notna() & ~scores.between(1, 5)]
    if not invalid_scores.empty:
        raise ValueError("importance_score must be between 1 and 5")


def _event_row(event: EventMetadataConfig) -> dict[str, Any]:
    event_time_utc = _local_event_time_to_utc(event.event_time_local, event.timezone)
    return {
        "event_id": event.event_id,
        "event_type": event.event_type,
        "event_name": event.event_name,
        "event_time_utc": pd.Timestamp(event_time_utc),
        "event_time_local": event.event_time_local,
        "timezone": event.timezone,
        "description": event.description,
        "source_url": event.source_url,
        "affected_candidates": event.affected_candidates,
        "importance_score": event.importance_score,
        "notes": event.notes,
    }


def _local_event_time_to_utc(value: str, timezone: str):
    try:
        ZoneInfo(timezone)
    except ZoneInfoNotFoundError as error:
        raise ValueError(f"Unknown timezone for event timestamp: {timezone}") from error
    return to_utc(value, source_timezone=timezone)


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    args = build_parser().parse_args(argv)
    config = load_project_config(args.config_path)
    frame = normalize_events(
        config=config,
        events_source=Path(args.events_source) if args.events_source else None,
        output_path=Path(args.output_path) if args.output_path else None,
    )
    output_path = Path(args.output_path) if args.output_path else config.events.source_file
    LOGGER.info("Wrote %s campaign events to %s", len(frame), output_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
