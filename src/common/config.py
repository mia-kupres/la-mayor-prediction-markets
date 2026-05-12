"""Project configuration and environment loading."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, field_validator

DEFAULT_CONFIG_PATH = Path("config/markets.yaml")
DEFAULT_EVENTS_PATH = Path("data/clean/events.parquet")
DEFAULT_EVENTS_SOURCE_PATH = Path("config/events.yaml")


class StrictBaseModel(BaseModel):
    """Base config model that rejects misspelled fields."""

    model_config = ConfigDict(extra="forbid")


class CandidateConfig(StrictBaseModel):
    name: str
    aliases: list[str] = Field(default_factory=list)
    notes: str | None = None


class KalshiMarketConfig(StrictBaseModel):
    candidate: str
    ticker: str | None = None
    market_id: str | None = None
    series_ticker: str | None = None
    event_ticker: str | None = None
    market_title: str | None = None
    market_status: str | None = None
    market_url: str | None = None
    discovered_at_utc: str | None = None
    discovery_query: str | None = None
    reviewed: bool = False


class KalshiConfig(StrictBaseModel):
    event_ticker: str | None = None
    markets: list[KalshiMarketConfig] = Field(default_factory=list)


class PolymarketMarketConfig(StrictBaseModel):
    candidate: str
    token_id: str | None = None
    market_id: str | None = None
    condition_id: str | None = None
    event_id: str | None = None
    event_slug: str | None = None
    market_slug: str | None = None
    question: str | None = None
    outcome_name: str | None = None
    market_url: str | None = None
    discovered_at_utc: str | None = None
    discovery_query: str | None = None
    reviewed: bool = False


class PolymarketConfig(StrictBaseModel):
    event_slug: str | None = None
    markets: list[PolymarketMarketConfig] = Field(default_factory=list)


class EventMetadataConfig(StrictBaseModel):
    event_id: str
    event_type: str
    event_name: str
    event_time_local: str
    timezone: str = "America/Los_Angeles"
    description: str | None = None
    source_url: str | None = None
    affected_candidates: list[str] = Field(default_factory=list)
    importance_score: int | None = None
    notes: str | None = None

    @field_validator("importance_score")
    @classmethod
    def importance_score_in_range(cls, value: int | None) -> int | None:
        if value is not None and not 1 <= value <= 5:
            raise ValueError("importance_score must be between 1 and 5")
        return value


class EventsConfig(StrictBaseModel):
    source_file: Path = DEFAULT_EVENTS_PATH
    source_yaml: Path | None = DEFAULT_EVENTS_SOURCE_PATH
    items: list[EventMetadataConfig] = Field(default_factory=list)


class ProjectConfig(StrictBaseModel):
    candidates: list[CandidateConfig] = Field(default_factory=list)
    kalshi: KalshiConfig = Field(default_factory=KalshiConfig)
    polymarket: PolymarketConfig = Field(default_factory=PolymarketConfig)
    events: EventsConfig = Field(default_factory=EventsConfig)


class RuntimeSettings(BaseModel):
    """Runtime settings sourced from environment variables."""

    kalshi_api_key_id: str | None = None
    kalshi_private_key_path: Path | None = None
    kalshi_api_base_url: str = "https://external-api.kalshi.com/trade-api/v2"
    polymarket_gamma_api_base_url: str = "https://gamma-api.polymarket.com"
    polymarket_clob_api_base_url: str = "https://clob.polymarket.com"
    polymarket_data_api_base_url: str = "https://data-api.polymarket.com"
    request_timeout_seconds: float = 30.0

    @field_validator("request_timeout_seconds")
    @classmethod
    def request_timeout_must_be_positive(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("request_timeout_seconds must be positive")
        return value


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists() or path.stat().st_size == 0:
        return {}

    with path.open("r", encoding="utf-8") as file:
        payload = yaml.safe_load(file)

    if payload is None:
        return {}
    if not isinstance(payload, dict):
        raise ValueError(f"Expected a YAML mapping in {path}")
    return payload


def load_project_config(path: Path | str = DEFAULT_CONFIG_PATH) -> ProjectConfig:
    """Load and validate project market configuration."""

    config_path = Path(path)
    return ProjectConfig.model_validate(_read_yaml(config_path))


def project_config_to_dict(config: ProjectConfig) -> dict[str, Any]:
    """Return a YAML-serializable config mapping."""

    return config.model_dump(mode="json", exclude_none=True)


def write_project_config(
    config: ProjectConfig,
    path: Path | str = DEFAULT_CONFIG_PATH,
) -> Path:
    """Write project configuration to YAML."""

    config_path = Path(path)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    payload = project_config_to_dict(config)
    with config_path.open("w", encoding="utf-8") as file:
        yaml.safe_dump(payload, file, sort_keys=False)
    return config_path


def load_runtime_settings(
    env_path: Path | str = Path(".env"),
    *,
    override: bool = False,
) -> RuntimeSettings:
    """Load runtime settings from a local .env file and process environment."""

    env_file = Path(env_path)
    if env_file.exists():
        load_dotenv(env_file, override=override)

    private_key_path = os.getenv("KALSHI_PRIVATE_KEY_PATH") or None

    return RuntimeSettings(
        kalshi_api_key_id=os.getenv("KALSHI_API_KEY_ID") or None,
        kalshi_private_key_path=Path(private_key_path) if private_key_path else None,
        kalshi_api_base_url=os.getenv(
            "KALSHI_API_BASE_URL",
            RuntimeSettings.model_fields["kalshi_api_base_url"].default,
        ),
        polymarket_gamma_api_base_url=os.getenv(
            "POLYMARKET_GAMMA_API_BASE_URL",
            RuntimeSettings.model_fields["polymarket_gamma_api_base_url"].default,
        ),
        polymarket_clob_api_base_url=os.getenv(
            "POLYMARKET_CLOB_API_BASE_URL",
            RuntimeSettings.model_fields["polymarket_clob_api_base_url"].default,
        ),
        polymarket_data_api_base_url=os.getenv(
            "POLYMARKET_DATA_API_BASE_URL",
            RuntimeSettings.model_fields["polymarket_data_api_base_url"].default,
        ),
        request_timeout_seconds=float(os.getenv("REQUEST_TIMEOUT_SECONDS", "30")),
    )
