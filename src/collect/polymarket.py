"""Polymarket raw data collector."""

from __future__ import annotations

import argparse
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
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

DEFAULT_RAW_DIR = Path("data/raw/polymarket")
DEFAULT_PAGE_LIMIT = 500
DEFAULT_FIDELITY = 10
LOGGER = get_logger(__name__)


@dataclass(frozen=True)
class CollectionSummary:
    platform: str
    markets_configured: int
    records_written: dict[str, int]
    raw_dir: Path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Collect raw Polymarket data for the LA mayoral research project."
    )
    parser.add_argument("--start", required=True, help="Start date or UTC timestamp.")
    parser.add_argument("--end", required=True, help="End date or UTC timestamp.")
    parser.add_argument("--config-path", default=str(DEFAULT_CONFIG_PATH))
    parser.add_argument("--raw-dir", default=str(DEFAULT_RAW_DIR))
    parser.add_argument("--interval", default="1m")
    parser.add_argument("--fidelity", type=int, default=DEFAULT_FIDELITY)
    parser.add_argument("--page-limit", type=int, default=DEFAULT_PAGE_LIMIT)
    parser.add_argument("--max-trade-pages", type=int, default=10)
    parser.add_argument("--skip-market-metadata", action="store_true")
    parser.add_argument("--skip-price-history", action="store_true")
    parser.add_argument("--skip-trades", action="store_true")
    parser.add_argument("--skip-orderbooks", action="store_true")
    return parser


def collect_polymarket_data(
    *,
    config: ProjectConfig,
    settings: RuntimeSettings,
    start: datetime,
    end: datetime,
    raw_dir: Path = DEFAULT_RAW_DIR,
    client: httpx.Client | None = None,
    interval: str = "1m",
    fidelity: int = DEFAULT_FIDELITY,
    page_limit: int = DEFAULT_PAGE_LIMIT,
    max_trade_pages: int = 10,
    include_market_metadata: bool = True,
    include_price_history: bool = True,
    include_trades: bool = True,
    include_orderbooks: bool = True,
    retries: int = 2,
    backoff_seconds: float = 0.5,
) -> CollectionSummary:
    """Collect raw Polymarket API pages and append them to JSONL.GZ archives."""

    markets = list(config.polymarket.markets)
    token_ids = sorted({market.token_id for market in markets if market.token_id})
    counts: Counter[str] = Counter()
    collection_time = format_utc(utc_now())
    sink = RawArchiveSink(
        platform="polymarket",
        raw_dir=raw_dir,
        collection_time_utc=collection_time,
    )

    if not markets:
        LOGGER.warning("No Polymarket markets configured in config/markets.yaml")
        return CollectionSummary("polymarket", 0, {}, raw_dir)

    owns_client = client is None
    http_client = client or httpx.Client(timeout=settings.request_timeout_seconds)
    try:
        start_ts = int(start.timestamp())
        end_ts = int(end.timestamp())

        if include_market_metadata:
            _collect_polymarket_market_metadata(
                http_client,
                sink=sink,
                settings=settings,
                config=config,
                counts=counts,
                retries=retries,
                backoff_seconds=backoff_seconds,
            )
        if include_price_history and token_ids:
            _collect_polymarket_price_history(
                http_client,
                sink=sink,
                settings=settings,
                token_ids=token_ids,
                start_ts=start_ts,
                end_ts=end_ts,
                interval=interval,
                fidelity=fidelity,
                counts=counts,
                retries=retries,
                backoff_seconds=backoff_seconds,
            )
        if include_trades:
            _collect_polymarket_trades(
                http_client,
                sink=sink,
                settings=settings,
                config=config,
                start_ts=start_ts,
                end_ts=end_ts,
                counts=counts,
                page_limit=page_limit,
                max_pages=max_trade_pages,
                retries=retries,
                backoff_seconds=backoff_seconds,
            )
        if include_orderbooks and token_ids:
            _collect_polymarket_orderbooks(
                http_client,
                sink=sink,
                settings=settings,
                token_ids=token_ids,
                counts=counts,
                retries=retries,
                backoff_seconds=backoff_seconds,
            )
    finally:
        if owns_client:
            http_client.close()

    return CollectionSummary(
        platform="polymarket",
        markets_configured=len(markets),
        records_written=dict(counts),
        raw_dir=raw_dir,
    )


def _collect_polymarket_market_metadata(
    client: httpx.Client,
    *,
    sink: RawArchiveSink,
    settings: RuntimeSettings,
    config: ProjectConfig,
    counts: Counter[str],
    retries: int,
    backoff_seconds: float,
) -> None:
    base_url = settings.polymarket_gamma_api_base_url.rstrip("/")
    if config.polymarket.event_slug:
        path = f"/events/slug/{config.polymarket.event_slug}"
        response = request_json(
            client,
            "GET",
            f"{base_url}{path}",
            retries=retries,
            backoff_seconds=backoff_seconds,
        )
        _archive_response(sink, "markets", "GET", path, {}, response, counts)
        return

    event_ids = sorted({market.event_id for market in config.polymarket.markets if market.event_id})
    if event_ids:
        for event_id in event_ids:
            path = f"/events/{event_id}"
            response = request_json(
                client,
                "GET",
                f"{base_url}{path}",
                retries=retries,
                backoff_seconds=backoff_seconds,
            )
            _archive_response(sink, "markets", "GET", path, {}, response, counts)
        return

    for market_id in sorted({market.market_id for market in config.polymarket.markets if market.market_id}):
        path = f"/markets/{market_id}"
        response = request_json(
            client,
            "GET",
            f"{base_url}{path}",
            retries=retries,
            backoff_seconds=backoff_seconds,
        )
        _archive_response(sink, "markets", "GET", path, {}, response, counts)


def _collect_polymarket_price_history(
    client: httpx.Client,
    *,
    sink: RawArchiveSink,
    settings: RuntimeSettings,
    token_ids: list[str],
    start_ts: int,
    end_ts: int,
    interval: str,
    fidelity: int,
    counts: Counter[str],
    retries: int,
    backoff_seconds: float,
) -> None:
    base_url = settings.polymarket_clob_api_base_url.rstrip("/")
    for token_chunk in _chunked(token_ids, 20):
        body = {
            "markets": token_chunk,
            "start_ts": start_ts,
            "end_ts": end_ts,
            "interval": interval,
            "fidelity": fidelity,
        }
        response = request_json(
            client,
            "POST",
            f"{base_url}/batch-prices-history",
            json=body,
            retries=retries,
            backoff_seconds=backoff_seconds,
        )
        _archive_response(
            sink,
            "prices_history",
            "POST",
            "/batch-prices-history",
            body,
            response,
            counts,
        )


def _collect_polymarket_trades(
    client: httpx.Client,
    *,
    sink: RawArchiveSink,
    settings: RuntimeSettings,
    config: ProjectConfig,
    start_ts: int,
    end_ts: int,
    counts: Counter[str],
    page_limit: int,
    max_pages: int,
    retries: int,
    backoff_seconds: float,
) -> None:
    base_url = settings.polymarket_data_api_base_url.rstrip("/")
    event_ids = sorted({market.event_id for market in config.polymarket.markets if market.event_id})
    condition_ids = sorted(
        {market.condition_id for market in config.polymarket.markets if market.condition_id}
    )
    if not event_ids and not condition_ids:
        LOGGER.warning("No Polymarket event IDs or condition IDs available for trade collection")
        return

    base_params: dict[str, Any] = {"limit": page_limit}
    if event_ids:
        base_params["eventId"] = ",".join(event_ids)
    else:
        base_params["market"] = ",".join(condition_ids)

    for page in range(max_pages):
        params = dict(base_params)
        params["offset"] = page * page_limit
        request_metadata = dict(params)
        request_metadata["start_ts"] = start_ts
        request_metadata["end_ts"] = end_ts
        request_metadata["timestamp_filter_note"] = (
            "The public Polymarket Data API /trades endpoint does not expose "
            "timestamp range filters; normalize later by trade timestamp."
        )

        try:
            response = request_json(
                client,
                "GET",
                f"{base_url}/trades",
                params=params,
                retries=retries,
                backoff_seconds=backoff_seconds,
            )
        except httpx.HTTPStatusError as error:
            if _is_terminal_trade_pagination_error(error, page):
                LOGGER.warning(
                    "Stopping Polymarket trade pagination at offset %s after %s "
                    "archived page(s): %s",
                    params["offset"],
                    page,
                    error.response.text,
                )
                break
            raise
        _archive_response(sink, "trades", "GET", "/trades", request_metadata, response, counts)

        if not isinstance(response.payload, list) or len(response.payload) < page_limit:
            break


def _is_terminal_trade_pagination_error(
    error: httpx.HTTPStatusError,
    page: int,
) -> bool:
    return (
        error.response.status_code == 400
        and page > 0
        and "offset" in error.response.text.lower()
    )


def _collect_polymarket_orderbooks(
    client: httpx.Client,
    *,
    sink: RawArchiveSink,
    settings: RuntimeSettings,
    token_ids: list[str],
    counts: Counter[str],
    retries: int,
    backoff_seconds: float,
) -> None:
    base_url = settings.polymarket_clob_api_base_url.rstrip("/")
    for token_chunk in _chunked(token_ids, 20):
        body = [{"token_id": token_id} for token_id in token_chunk]
        response = request_json(
            client,
            "POST",
            f"{base_url}/books",
            json=body,
            retries=retries,
            backoff_seconds=backoff_seconds,
        )
        _archive_response(sink, "orderbooks", "POST", "/books", body, response, counts)


def _archive_response(
    sink: RawArchiveSink,
    endpoint: str,
    method: str,
    path: str,
    params_or_body: Any,
    response: JsonResponse,
    counts: Counter[str],
) -> None:
    request_key = "json" if method == "POST" else "params"
    sink.write(
        endpoint=endpoint,
        request={"method": method, "path": path, request_key: params_or_body},
        response=response.payload,
        status_code=response.status_code,
        url=response.url,
    )
    counts[endpoint] += 1


def _chunked(items: list[str], size: int) -> Iterable[list[str]]:
    for index in range(0, len(items), size):
        yield items[index : index + size]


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
        summary = collect_polymarket_data(
            config=config,
            settings=settings,
            start=parse_cli_datetime(args.start),
            end=parse_cli_datetime(args.end, end_of_day=True),
            raw_dir=Path(args.raw_dir),
            interval=args.interval,
            fidelity=args.fidelity,
            page_limit=args.page_limit,
            max_trade_pages=args.max_trade_pages,
            include_market_metadata=not args.skip_market_metadata,
            include_price_history=not args.skip_price_history,
            include_trades=not args.skip_trades,
            include_orderbooks=not args.skip_orderbooks,
        )
    except httpx.HTTPError as error:
        LOGGER.error("Polymarket collection failed: %s", error)
        return 1

    LOGGER.info(
        "Collected Polymarket raw data for %s markets into %s: %s",
        summary.markets_configured,
        summary.raw_dir,
        summary.records_written,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
