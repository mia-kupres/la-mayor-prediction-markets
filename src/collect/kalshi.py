"""Kalshi raw data collector."""

from __future__ import annotations

import argparse
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from src.collect.http import JsonResponse, request_json
from src.collect.raw import RawArchiveSink
from src.common.config import (DEFAULT_CONFIG_PATH, ProjectConfig,
                               RuntimeSettings, load_project_config,
                               load_runtime_settings)
from src.common.logging import configure_logging, get_logger
from src.common.time import format_utc, to_utc, utc_now

DEFAULT_RAW_DIR = Path("data/raw/kalshi")
DEFAULT_PAGE_LIMIT = 1000
DEFAULT_PERIOD_INTERVAL = 1
MAX_CANDLESTICKS_PER_REQUEST = 10_000
MAX_MARKETS_PER_CANDLESTICK_REQUEST = 100
LOGGER = get_logger(__name__)


@dataclass(frozen=True)
class CollectionSummary:
    platform: str
    markets_configured: int
    records_written: dict[str, int]
    raw_dir: Path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Collect raw Kalshi market data for the LA mayoral research project."
    )
    parser.add_argument("--start", required=True, help="Start date or UTC timestamp.")
    parser.add_argument("--end", required=True, help="End date or UTC timestamp.")
    parser.add_argument("--config-path", default=str(DEFAULT_CONFIG_PATH))
    parser.add_argument("--raw-dir", default=str(DEFAULT_RAW_DIR))
    parser.add_argument("--period-interval", type=int, default=DEFAULT_PERIOD_INTERVAL)
    parser.add_argument(
        "--max-candlesticks-per-request",
        type=int,
        default=MAX_CANDLESTICKS_PER_REQUEST,
    )
    parser.add_argument("--page-limit", type=int, default=DEFAULT_PAGE_LIMIT)
    parser.add_argument("--orderbook-depth", type=int, default=100)
    parser.add_argument("--max-trade-pages", type=int, default=25)
    parser.add_argument("--skip-market-metadata", action="store_true")
    parser.add_argument("--skip-candlesticks", action="store_true")
    parser.add_argument("--skip-trades", action="store_true")
    parser.add_argument("--skip-orderbooks", action="store_true")
    return parser


def collect_kalshi_data(
    *,
    config: ProjectConfig,
    settings: RuntimeSettings,
    start: datetime,
    end: datetime,
    raw_dir: Path = DEFAULT_RAW_DIR,
    client: httpx.Client | None = None,
    period_interval: int = DEFAULT_PERIOD_INTERVAL,
    max_candlesticks_per_request: int = MAX_CANDLESTICKS_PER_REQUEST,
    page_limit: int = DEFAULT_PAGE_LIMIT,
    orderbook_depth: int = 100,
    max_trade_pages: int = 25,
    include_market_metadata: bool = True,
    include_candlesticks: bool = True,
    include_trades: bool = True,
    include_orderbooks: bool = True,
    retries: int = 2,
    backoff_seconds: float = 0.5,
) -> CollectionSummary:
    """Collect raw Kalshi API pages and append them to JSONL.GZ archives."""

    tickers = sorted({market.ticker for market in config.kalshi.markets if market.ticker})
    counts: Counter[str] = Counter()
    collection_time = format_utc(utc_now())
    sink = RawArchiveSink(
        platform="kalshi",
        raw_dir=raw_dir,
        collection_time_utc=collection_time,
    )

    if not tickers:
        LOGGER.warning("No Kalshi tickers configured in config/markets.yaml")
        return CollectionSummary("kalshi", 0, {}, raw_dir)

    owns_client = client is None
    http_client = client or httpx.Client(timeout=settings.request_timeout_seconds)
    try:
        base_url = settings.kalshi_api_base_url.rstrip("/")
        start_ts = int(start.timestamp())
        end_ts = int(end.timestamp())

        if include_market_metadata:
            _collect_kalshi_market_metadata(
                http_client,
                sink=sink,
                base_url=base_url,
                tickers=tickers,
                counts=counts,
                page_limit=page_limit,
                retries=retries,
                backoff_seconds=backoff_seconds,
            )
        if include_candlesticks:
            _collect_kalshi_candlesticks(
                http_client,
                sink=sink,
                base_url=base_url,
                tickers=tickers,
                start_ts=start_ts,
                end_ts=end_ts,
                period_interval=period_interval,
                max_candlesticks_per_request=max_candlesticks_per_request,
                counts=counts,
                retries=retries,
                backoff_seconds=backoff_seconds,
            )
        if include_trades:
            _collect_kalshi_trades(
                http_client,
                sink=sink,
                base_url=base_url,
                tickers=tickers,
                start_ts=start_ts,
                end_ts=end_ts,
                counts=counts,
                page_limit=page_limit,
                max_pages=max_trade_pages,
                retries=retries,
                backoff_seconds=backoff_seconds,
            )
        if include_orderbooks:
            _collect_kalshi_orderbooks(
                http_client,
                sink=sink,
                base_url=base_url,
                tickers=tickers,
                depth=orderbook_depth,
                counts=counts,
                retries=retries,
                backoff_seconds=backoff_seconds,
            )
    finally:
        if owns_client:
            http_client.close()

    return CollectionSummary(
        platform="kalshi",
        markets_configured=len(tickers),
        records_written=dict(counts),
        raw_dir=raw_dir,
    )


def _collect_kalshi_market_metadata(
    client: httpx.Client,
    *,
    sink: RawArchiveSink,
    base_url: str,
    tickers: list[str],
    counts: Counter[str],
    page_limit: int,
    retries: int,
    backoff_seconds: float,
) -> None:
    for ticker_chunk in _chunked(tickers, 100):
        params = {
            "limit": min(page_limit, DEFAULT_PAGE_LIMIT),
            "tickers": ",".join(ticker_chunk),
        }
        response = request_json(
            client,
            "GET",
            f"{base_url}/markets",
            params=params,
            retries=retries,
            backoff_seconds=backoff_seconds,
        )
        _archive_response(sink, "markets", "GET", "/markets", params, response, counts)


def _collect_kalshi_candlesticks(
    client: httpx.Client,
    *,
    sink: RawArchiveSink,
    base_url: str,
    tickers: list[str],
    start_ts: int,
    end_ts: int,
    period_interval: int,
    max_candlesticks_per_request: int,
    counts: Counter[str],
    retries: int,
    backoff_seconds: float,
) -> None:
    for ticker_chunk in _chunked(tickers, MAX_MARKETS_PER_CANDLESTICK_REQUEST):
        for window_start_ts, window_end_ts in _candlestick_time_windows(
            start_ts=start_ts,
            end_ts=end_ts,
            period_interval=period_interval,
            market_count=len(ticker_chunk),
            max_candlesticks_per_request=max_candlesticks_per_request,
        ):
            params = {
                "market_tickers": ",".join(ticker_chunk),
                "start_ts": window_start_ts,
                "end_ts": window_end_ts,
                "period_interval": period_interval,
            }
            response = request_json(
                client,
                "GET",
                f"{base_url}/markets/candlesticks",
                params=params,
                retries=retries,
                backoff_seconds=backoff_seconds,
            )
            _archive_response(
                sink,
                "candlesticks",
                "GET",
                "/markets/candlesticks",
                params,
                response,
                counts,
            )


def _collect_kalshi_trades(
    client: httpx.Client,
    *,
    sink: RawArchiveSink,
    base_url: str,
    tickers: list[str],
    start_ts: int,
    end_ts: int,
    counts: Counter[str],
    page_limit: int,
    max_pages: int,
    retries: int,
    backoff_seconds: float,
) -> None:
    for ticker in tickers:
        cursor: str | None = None
        for _page in range(max_pages):
            params: dict[str, Any] = {
                "ticker": ticker,
                "min_ts": start_ts,
                "max_ts": end_ts,
                "limit": min(page_limit, DEFAULT_PAGE_LIMIT),
            }
            if cursor:
                params["cursor"] = cursor

            response = request_json(
                client,
                "GET",
                f"{base_url}/markets/trades",
                params=params,
                retries=retries,
                backoff_seconds=backoff_seconds,
            )
            _archive_response(sink, "trades", "GET", "/markets/trades", params, response, counts)

            if not isinstance(response.payload, dict):
                break
            cursor = response.payload.get("cursor") or None
            if not cursor:
                break


def _collect_kalshi_orderbooks(
    client: httpx.Client,
    *,
    sink: RawArchiveSink,
    base_url: str,
    tickers: list[str],
    depth: int,
    counts: Counter[str],
    retries: int,
    backoff_seconds: float,
) -> None:
    for ticker in tickers:
        path = f"/markets/{ticker}/orderbook"
        params = {"depth": depth}
        response = request_json(
            client,
            "GET",
            f"{base_url}{path}",
            params=params,
            retries=retries,
            backoff_seconds=backoff_seconds,
        )
        _archive_response(sink, "orderbooks", "GET", path, params, response, counts)


def _archive_response(
    sink: RawArchiveSink,
    endpoint: str,
    method: str,
    path: str,
    params: dict[str, Any],
    response: JsonResponse,
    counts: Counter[str],
) -> None:
    sink.write(
        endpoint=endpoint,
        request={"method": method, "path": path, "params": params},
        response=response.payload,
        status_code=response.status_code,
        url=response.url,
    )
    counts[endpoint] += 1


def _chunked(items: list[str], size: int) -> Iterable[list[str]]:
    for index in range(0, len(items), size):
        yield items[index : index + size]


def _candlestick_time_windows(
    *,
    start_ts: int,
    end_ts: int,
    period_interval: int,
    market_count: int,
    max_candlesticks_per_request: int,
) -> Iterable[tuple[int, int]]:
    if period_interval <= 0:
        raise ValueError("period_interval must be positive")
    if market_count <= 0:
        return
    if max_candlesticks_per_request <= 0:
        raise ValueError("max_candlesticks_per_request must be positive")
    if start_ts > end_ts:
        raise ValueError("start must be before or equal to end")

    max_periods = max_candlesticks_per_request // market_count
    if max_periods < 1:
        raise ValueError(
            "max_candlesticks_per_request must be at least the number of markets "
            "in each request"
        )

    window_seconds = max_periods * period_interval * 60
    current_start = start_ts
    while current_start <= end_ts:
        current_end = min(end_ts, current_start + window_seconds - 1)
        yield current_start, current_end
        current_start = current_end + 1


def parse_cli_datetime(value: str, *, end_of_day: bool = False) -> datetime:
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        suffix = "T23:59:59+00:00" if end_of_day else "T00:00:00+00:00"
        return datetime.fromisoformat(value + suffix)
    return to_utc(value, source_timezone="UTC")


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    args = build_parser().parse_args(argv)
    config = load_project_config(args.config_path)
    settings = load_runtime_settings()
    try:
        summary = collect_kalshi_data(
            config=config,
            settings=settings,
            start=parse_cli_datetime(args.start),
            end=parse_cli_datetime(args.end, end_of_day=True),
            raw_dir=Path(args.raw_dir),
            period_interval=args.period_interval,
            max_candlesticks_per_request=args.max_candlesticks_per_request,
            page_limit=args.page_limit,
            orderbook_depth=args.orderbook_depth,
            max_trade_pages=args.max_trade_pages,
            include_market_metadata=not args.skip_market_metadata,
            include_candlesticks=not args.skip_candlesticks,
            include_trades=not args.skip_trades,
            include_orderbooks=not args.skip_orderbooks,
        )
    except httpx.HTTPError as error:
        LOGGER.error("Kalshi collection failed: %s", error)
        return 1

    LOGGER.info(
        "Collected Kalshi raw data for %s markets into %s: %s",
        summary.markets_configured,
        summary.raw_dir,
        summary.records_written,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
