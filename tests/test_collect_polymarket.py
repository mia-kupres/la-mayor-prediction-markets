"""Tests for the Polymarket raw collector."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx

from src.collect.polymarket import collect_polymarket_data
from src.common.config import ProjectConfig, RuntimeSettings
from src.common.io import read_jsonl_records


def test_collect_polymarket_data_archives_all_endpoint_types(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.url.host == "gamma.test" and path.endswith("/events/slug/la-mayor-2026"):
            return httpx.Response(
                200,
                json={
                    "id": "event-1",
                    "slug": "la-mayor-2026",
                    "markets": [{"id": "market-1"}],
                },
            )
        if request.url.host == "clob.test" and path.endswith("/batch-prices-history"):
            body = json.loads(request.content)
            assert body["markets"] == ["token-1"]
            return httpx.Response(200, json={"token-1": [{"t": 1, "p": 0.5}]})
        if request.url.host == "data.test" and path.endswith("/trades"):
            assert request.url.params["eventId"] == "event-1"
            return httpx.Response(200, json=[{"id": "trade-1"}])
        if request.url.host == "clob.test" and path.endswith("/books"):
            body = json.loads(request.content)
            assert body == [{"token_id": "token-1"}]
            return httpx.Response(200, json=[{"market": "token-1", "bids": []}])
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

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
                }
            ],
        }
    )
    settings = RuntimeSettings(
        polymarket_gamma_api_base_url="https://gamma.test",
        polymarket_clob_api_base_url="https://clob.test",
        polymarket_data_api_base_url="https://data.test",
    )

    summary = collect_polymarket_data(
        config=config,
        settings=settings,
        start=datetime(2026, 5, 1, tzinfo=UTC),
        end=datetime(2026, 5, 2, tzinfo=UTC),
        raw_dir=tmp_path,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        retries=0,
        backoff_seconds=0,
    )

    assert summary.records_written == {
        "markets": 1,
        "prices_history": 1,
        "trades": 1,
        "orderbooks": 1,
    }
    price_records = read_jsonl_records(tmp_path / "prices_history_*.jsonl.gz")
    assert len(price_records) == 1
    assert price_records[0]["request"]["json"]["start_ts"] == 1777593600
    assert price_records[0]["request"]["json"]["end_ts"] == 1777680000
    trade_records = read_jsonl_records(tmp_path / "trades_*.jsonl.gz")
    assert "timestamp_filter_note" in trade_records[0]["request"]["params"]


def test_collect_polymarket_data_no_configured_markets(tmp_path: Path) -> None:
    summary = collect_polymarket_data(
        config=ProjectConfig(),
        settings=RuntimeSettings(),
        start=datetime(2026, 5, 1, tzinfo=UTC),
        end=datetime(2026, 5, 2, tzinfo=UTC),
        raw_dir=tmp_path,
        retries=0,
        backoff_seconds=0,
    )

    assert summary.records_written == {}
    assert not list(tmp_path.glob("*.jsonl.gz"))


def test_collect_polymarket_trades_stops_on_terminal_pagination_400(
    tmp_path: Path,
) -> None:
    requested_offsets: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_offsets.append(request.url.params["offset"])
        if request.url.params["offset"] == "0":
            return httpx.Response(200, json=[{"id": "trade-1"}])
        return httpx.Response(
            400,
            json={"error": "max historical activity offset of 3000 exceeded"},
        )

    config = ProjectConfig(
        polymarket={
            "markets": [
                {
                    "candidate": "Karen Bass",
                    "event_id": "event-1",
                }
            ],
        }
    )
    settings = RuntimeSettings(polymarket_data_api_base_url="https://data.test")

    summary = collect_polymarket_data(
        config=config,
        settings=settings,
        start=datetime(2026, 5, 1, tzinfo=UTC),
        end=datetime(2026, 5, 2, tzinfo=UTC),
        raw_dir=tmp_path,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        page_limit=1,
        max_trade_pages=3,
        include_market_metadata=False,
        include_price_history=False,
        include_orderbooks=False,
        retries=0,
        backoff_seconds=0,
    )

    assert requested_offsets == ["0", "1"]
    assert summary.records_written == {"trades": 1}
