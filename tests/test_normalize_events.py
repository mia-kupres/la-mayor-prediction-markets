"""Tests for campaign event normalization."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from src.common.config import ProjectConfig
from src.common.schema import EVENTS_SCHEMA
from src.transform.normalize_events import load_event_source, normalize_events


def test_normalize_events_converts_local_time_and_writes_schema(tmp_path: Path) -> None:
    events_path = tmp_path / "events.yaml"
    output_path = tmp_path / "events.parquet"
    events_path.write_text(
        """
events:
  - event_id: debate_2026_05_04
    event_type: debate
    event_name: LA mayoral debate
    event_time_local: "2026-05-04T18:00:00"
    timezone: America/Los_Angeles
    description: Debate involving major LA mayoral candidates
    source_url: https://example.test/debate
    affected_candidates:
      - Karen Bass
      - Spencer Pratt
    importance_score: 5
    notes: Fixture event
""",
        encoding="utf-8",
    )
    config = ProjectConfig(events={"source_yaml": events_path, "source_file": output_path})

    frame = normalize_events(config=config)

    assert len(frame) == 1
    row = frame.iloc[0]
    assert row["event_id"] == "debate_2026_05_04"
    assert row["event_time_utc"].to_pydatetime() == datetime(2026, 5, 5, 1, 0, tzinfo=UTC)
    assert row["affected_candidates"] == ["Karen Bass", "Spencer Pratt"]
    table = pq.read_table(output_path)
    assert table.schema == EVENTS_SCHEMA
    assert table.num_rows == 1


def test_normalize_events_supports_inline_config_items(tmp_path: Path) -> None:
    output_path = tmp_path / "events.parquet"
    config = ProjectConfig(
        events={
            "source_yaml": tmp_path / "missing.yaml",
            "source_file": output_path,
            "items": [
                {
                    "event_id": "poll_2026_05_01",
                    "event_type": "poll_release",
                    "event_name": "Poll released",
                    "event_time_local": "2026-05-01T09:00:00",
                    "timezone": "America/Los_Angeles",
                    "importance_score": 4,
                }
            ],
        }
    )

    frame = normalize_events(config=config)

    assert frame.iloc[0]["event_id"] == "poll_2026_05_01"
    assert pq.read_table(output_path).num_rows == 1


def test_normalize_events_rejects_duplicate_event_ids(tmp_path: Path) -> None:
    events_path = tmp_path / "events.yaml"
    output_path = tmp_path / "events.parquet"
    events_path.write_text(
        """
events:
  - event_id: duplicate
    event_type: debate
    event_name: First
    event_time_local: "2026-05-04T18:00:00"
  - event_id: duplicate
    event_type: poll_release
    event_name: Second
    event_time_local: "2026-05-05T09:00:00"
""",
        encoding="utf-8",
    )
    config = ProjectConfig(events={"source_yaml": events_path, "source_file": output_path})

    with pytest.raises(ValueError, match="Duplicate event_id"):
        normalize_events(config=config)


def test_normalize_events_rejects_unknown_timezone(tmp_path: Path) -> None:
    events_path = tmp_path / "events.yaml"
    events_path.write_text(
        """
events:
  - event_id: bad_tz
    event_type: news_event
    event_name: Bad timezone
    event_time_local: "2026-05-04T18:00:00"
    timezone: Not/AZone
""",
        encoding="utf-8",
    )
    config = ProjectConfig(events={"source_yaml": events_path})

    with pytest.raises(ValueError, match="Unknown timezone"):
        normalize_events(config=config)


def test_load_event_source_accepts_empty_missing_and_list_shapes(tmp_path: Path) -> None:
    missing_path = tmp_path / "missing.yaml"
    assert load_event_source(missing_path) == []

    list_path = tmp_path / "events.yaml"
    list_path.write_text(
        """
- event_id: announcement_2026_05_02
  event_type: candidate_announcement
  event_name: Candidate announcement
  event_time_local: "2026-05-02T10:00:00"
""",
        encoding="utf-8",
    )

    events = load_event_source(list_path)

    assert len(events) == 1
    assert events[0].event_id == "announcement_2026_05_02"


def test_normalize_events_writes_empty_table_for_empty_source(tmp_path: Path) -> None:
    output_path = tmp_path / "events.parquet"
    config = ProjectConfig(
        events={"source_yaml": tmp_path / "missing.yaml", "source_file": output_path}
    )

    frame = normalize_events(config=config)

    assert frame.empty
    table = pq.read_table(output_path)
    assert table.schema == EVENTS_SCHEMA
    assert table.num_rows == 0
