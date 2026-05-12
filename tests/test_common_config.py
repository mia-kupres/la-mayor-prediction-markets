"""Tests for project configuration helpers."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from src.common.config import (EventMetadataConfig, ProjectConfig,
                               load_project_config, load_runtime_settings,
                               write_project_config)


def test_load_project_config_from_yaml(tmp_path: Path) -> None:
    config_path = tmp_path / "markets.yaml"
    config_path.write_text(
        """
kalshi:
  event_ticker: KXMAYORLA-26
  markets:
    - candidate: Karen Bass
      ticker: KXMAYORLA-26-BASS
polymarket:
  event_slug: los-angeles-mayoral-election
  markets:
    - candidate: Karen Bass
      token_id: "123"
events:
  source_file: data/clean/events.parquet
  items:
    - event_id: debate_2026_05_04
      event_type: debate
      event_name: LA mayoral debate
      event_time_local: "2026-05-04T18:00:00"
      timezone: America/Los_Angeles
      importance_score: 5
""",
        encoding="utf-8",
    )

    config = load_project_config(config_path)

    assert config.kalshi.event_ticker == "KXMAYORLA-26"
    assert config.kalshi.markets[0].candidate == "Karen Bass"
    assert config.polymarket.event_slug == "los-angeles-mayoral-election"
    assert config.polymarket.markets[0].token_id == "123"
    assert config.events.source_file == Path("data/clean/events.parquet")
    assert config.events.items[0].event_id == "debate_2026_05_04"
    assert config.events.items[0].importance_score == 5


def test_load_project_config_defaults_for_empty_yaml(tmp_path: Path) -> None:
    config_path = tmp_path / "markets.yaml"
    config_path.write_text("", encoding="utf-8")

    config = load_project_config(config_path)

    assert config.kalshi.event_ticker is None
    assert config.kalshi.markets == []
    assert config.polymarket.markets == []
    assert config.candidates == []
    assert config.events.items == []


def test_load_project_config_rejects_unknown_fields(tmp_path: Path) -> None:
    config_path = tmp_path / "markets.yaml"
    config_path.write_text("unexpected: true\n", encoding="utf-8")

    with pytest.raises(ValidationError):
        load_project_config(config_path)


def test_load_runtime_settings_from_env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "KALSHI_API_KEY_ID",
        "KALSHI_PRIVATE_KEY_PATH",
        "KALSHI_API_BASE_URL",
        "POLYMARKET_GAMMA_API_BASE_URL",
        "POLYMARKET_CLOB_API_BASE_URL",
        "POLYMARKET_DATA_API_BASE_URL",
        "REQUEST_TIMEOUT_SECONDS",
    ):
        monkeypatch.delenv(name, raising=False)

    env_path = tmp_path / ".env"
    env_path.write_text(
        "\n".join(
            [
                "KALSHI_API_KEY_ID=test-key",
                "KALSHI_PRIVATE_KEY_PATH=/tmp/kalshi.pem",
                "POLYMARKET_DATA_API_BASE_URL=https://data.test",
                "REQUEST_TIMEOUT_SECONDS=12.5",
            ]
        ),
        encoding="utf-8",
    )

    settings = load_runtime_settings(env_path)

    assert settings.kalshi_api_key_id == "test-key"
    assert settings.kalshi_private_key_path == Path("/tmp/kalshi.pem")
    assert settings.polymarket_data_api_base_url == "https://data.test"
    assert settings.request_timeout_seconds == 12.5


def test_write_project_config_round_trip(tmp_path: Path) -> None:
    config_path = tmp_path / "markets.yaml"
    config = ProjectConfig(
        events={
            "items": [
                EventMetadataConfig(
                    event_id="poll_2026_05_01",
                    event_type="poll_release",
                    event_name="Poll released",
                    event_time_local="2026-05-01T09:00:00",
                    importance_score=4,
                )
            ]
        }
    )

    write_project_config(config, config_path)
    loaded = load_project_config(config_path)

    assert loaded.events.items[0].event_id == "poll_2026_05_01"
