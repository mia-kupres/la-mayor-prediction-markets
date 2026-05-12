"""Project configuration and environment loading."""

from __future__ import annotations

from pathlib import Path
import os
from typing import Any

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, field_validator
import yaml


DEFAULT_CONFIG_PATH = Path("config/markets.yaml")
DEFAULT_EVENTS_PATH = Path("data/clean/events.parquet")


class StrictBaseModel(BaseModel):
    """Base config model that rejects misspelled fields."""

    model_config = ConfigDict(extra="forbid")


class KalshiMarketConfig(StrictBaseModel):
    candidate: str
    ticker: str | None = None
    market_id: str | None = None
    market_url: str | None = None


class KalshiConfig(StrictBaseModel):
    event_ticker: str | None = None
    markets: list[KalshiMarketConfig] = Field(default_factory=list)


class PolymarketMarketConfig(StrictBaseModel):
    candidate: str
    token_id: str | None = None
    market_id: str | None = None
    condition_id: str | None = None
    outcome_name: str | None = None
    market_url: str | None = None


class PolymarketConfig(StrictBaseModel):
    event_slug: str | None = None
    markets: list[PolymarketMarketConfig] = Field(default_factory=list)


class EventsConfig(StrictBaseModel):
    source_file: Path = DEFAULT_EVENTS_PATH


class ProjectConfig(StrictBaseModel):
    kalshi: KalshiConfig = Field(default_factory=KalshiConfig)
    polymarket: PolymarketConfig = Field(default_factory=PolymarketConfig)
    events: EventsConfig = Field(default_factory=EventsConfig)


class RuntimeSettings(BaseModel):
    """Runtime settings sourced from environment variables."""

    kalshi_api_key_id: str | None = None
    kalshi_private_key_path: Path | None = None
    kalshi_api_base_url: str = "https://api.elections.kalshi.com/trade-api/v2"
    polymarket_gamma_api_base_url: str = "https://gamma-api.polymarket.com"
    polymarket_clob_api_base_url: str = "https://clob.polymarket.com"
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
        request_timeout_seconds=float(os.getenv("REQUEST_TIMEOUT_SECONDS", "30")),
    )
