"""Tests for the Kalshi raw collector."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import httpx

from src.collect.kalshi import collect_kalshi_data
from src.common.config import ProjectConfig, RuntimeSettings
from src.common.io import read_jsonl_records


def test_collect_kalshi_data_archives_all_endpoint_types(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/markets") and "ticker" not in request.url.params:
            return httpx.Response(
                200,
                json={
                    "markets": [{"ticker": "KXMAYORLA-26-BASS", "status": "active"}],
                    "cursor": "",
                },
            )
        if path.endswith("/markets/candlesticks"):
            return httpx.Response(
                200,
                json={"candlesticks": {"KXMAYORLA-26-BASS": []}},
            )
        if path.endswith("/markets/trades"):
            cursor = request.url.params.get("cursor")
            if not cursor:
                return httpx.Response(
                    200,
                    json={"trades": [{"trade_id": "one"}], "cursor": "next"},
                )
            return httpx.Response(
                200,
                json={"trades": [{"trade_id": "two"}], "cursor": ""},
            )
        if path.endswith("/markets/KXMAYORLA-26-BASS/orderbook"):
            return httpx.Response(200, json={"orderbook": {"yes": []}})
        raise AssertionError(f"Unexpected request path: {path}")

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
    settings = RuntimeSettings(kalshi_api_base_url="https://kalshi.test/trade-api/v2")

    summary = collect_kalshi_data(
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
        "candlesticks": 1,
        "trades": 2,
        "orderbooks": 1,
    }
    trade_records = read_jsonl_records(tmp_path / "trades_*.jsonl.gz")
    assert len(trade_records) == 2
    assert trade_records[0]["request"]["params"]["ticker"] == "KXMAYORLA-26-BASS"
    assert trade_records[1]["request"]["params"]["cursor"] == "next"


def test_collect_kalshi_candlesticks_splits_dense_multi_market_windows(
    tmp_path: Path,
) -> None:
    candlestick_requests: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/markets/candlesticks"):
            candlestick_requests.append(dict(request.url.params))
            return httpx.Response(200, json={"candlesticks": {}})
        raise AssertionError(f"Unexpected request path: {path}")

    tickers = [f"KXMAYORLA-26-C{index:02d}" for index in range(10)]
    config = ProjectConfig(
        kalshi={
            "markets": [
                {"candidate": f"Candidate {index}", "ticker": ticker}
                for index, ticker in enumerate(tickers)
            ]
        }
    )
    settings = RuntimeSettings(kalshi_api_base_url="https://kalshi.test/trade-api/v2")
    start = datetime(2026, 5, 1, tzinfo=UTC)
    end = datetime(2026, 5, 2, tzinfo=UTC)

    summary = collect_kalshi_data(
        config=config,
        settings=settings,
        start=start,
        end=end,
        raw_dir=tmp_path,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        period_interval=1,
        include_market_metadata=False,
        include_trades=False,
        include_orderbooks=False,
        retries=0,
        backoff_seconds=0,
    )

    start_ts = int(start.timestamp())
    end_ts = int(end.timestamp())
    first_window_end = start_ts + (1_000 * 60) - 1

    assert summary.records_written == {"candlesticks": 2}
    assert len(candlestick_requests) == 2
    assert candlestick_requests[0]["period_interval"] == "1"
    assert candlestick_requests[0]["market_tickers"] == ",".join(tickers)
    assert int(candlestick_requests[0]["start_ts"]) == start_ts
    assert int(candlestick_requests[0]["end_ts"]) == first_window_end
    assert int(candlestick_requests[1]["start_ts"]) == first_window_end + 1
    assert int(candlestick_requests[1]["end_ts"]) == end_ts


def test_collect_kalshi_data_no_configured_markets(tmp_path: Path) -> None:
    summary = collect_kalshi_data(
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
