"""Normalize raw Kalshi API archives into shared clean Parquet tables."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import pandas as pd

from src.common.config import (DEFAULT_CONFIG_PATH, KalshiMarketConfig,
                               ProjectConfig, load_project_config)
from src.common.logging import configure_logging, get_logger
from src.transform.common import dedupe_frame, first_present, frame_for_schema
from src.transform.common import has_raw_archives as common_has_raw_archives
from src.transform.common import (iter_raw_records, list_from_payload,
                                  parse_number, parse_optional_utc,
                                  parse_price, source_file,
                                  write_platform_clean_tables)

RAW_DIR = Path("data/raw/kalshi")
CLEAN_DIR = Path("data/clean")
LOGGER = get_logger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Normalize raw Kalshi archives.")
    parser.add_argument("--raw-dir", default=str(RAW_DIR))
    parser.add_argument("--clean-dir", default=str(CLEAN_DIR))
    parser.add_argument("--config-path", default=str(DEFAULT_CONFIG_PATH))
    return parser


def has_raw_archives(raw_dir: Path = RAW_DIR) -> bool:
    return common_has_raw_archives(raw_dir)


def normalize_kalshi(
    *,
    raw_dir: Path = RAW_DIR,
    clean_dir: Path = CLEAN_DIR,
    config: ProjectConfig | None = None,
) -> dict[str, pd.DataFrame]:
    """Normalize Kalshi raw wrapper archives into clean DataFrames and Parquet files."""

    project_config = config or load_project_config()
    context = _build_context(project_config)
    rows = {
        "markets": [],
        "contracts": [],
        "price_snapshots": [],
        "trades": [],
    }

    for path, raw_record in iter_raw_records(raw_dir):
        endpoint = raw_record.get("endpoint")
        response = raw_record.get("response")
        if endpoint == "markets":
            for market in _market_payloads(response):
                rows["markets"].append(_market_row(market, path, context))
                rows["contracts"].append(_contract_row(market, path, context))
        elif endpoint == "candlesticks":
            rows["price_snapshots"].extend(
                _candlestick_rows(raw_record, path, context)
            )
        elif endpoint == "orderbooks":
            row = _orderbook_row(raw_record, path, context)
            if row:
                rows["price_snapshots"].append(row)
        elif endpoint == "trades":
            rows["trades"].extend(_trade_rows(raw_record, path, context))

    for configured_market in project_config.kalshi.markets:
        if configured_market.ticker:
            rows["contracts"].append(_contract_row_from_config(configured_market))

    frames = {
        table_name: frame_for_schema(table_rows, table_name)
        for table_name, table_rows in rows.items()
    }
    frames["markets"] = dedupe_frame(frames["markets"], ["platform", "market_id"])
    frames["contracts"] = dedupe_frame(frames["contracts"], ["platform", "contract_id"])
    frames["price_snapshots"] = dedupe_frame(
        frames["price_snapshots"],
        ["platform", "contract_id", "timestamp_utc", "source_endpoint"],
    )
    frames["trades"] = dedupe_frame(frames["trades"], ["platform", "trade_id"])

    write_platform_clean_tables(platform="kalshi", clean_dir=clean_dir, tables=frames)
    return frames


def _build_context(config: ProjectConfig) -> dict[str, KalshiMarketConfig]:
    return {
        market.ticker: market
        for market in config.kalshi.markets
        if market.ticker is not None
    }


def _market_payloads(response: Any) -> list[dict[str, Any]]:
    return [
        market
        for market in list_from_payload(response, "markets", "market")
        if isinstance(market, dict)
    ]


def _market_row(
    market: dict[str, Any],
    raw_path: Path,
    context: dict[str, KalshiMarketConfig],
) -> dict[str, Any]:
    ticker = _ticker_from_payload(market)
    configured = context.get(ticker or "")
    event_ticker = first_present(market, "event_ticker", "eventTicker") or (
        configured.event_ticker if configured else None
    )
    title = first_present(market, "title", "market_title") or (
        configured.market_title if configured else None
    )

    return {
        "platform": "kalshi",
        "market_id": ticker,
        "event_id": event_ticker,
        "market_title": title,
        "market_url": first_present(market, "market_url", "url")
        or (configured.market_url if configured else None)
        or (f"https://kalshi.com/markets/{ticker}" if ticker else None),
        "market_status": first_present(market, "status", "market_status"),
        "open_time_utc": parse_optional_utc(
            first_present(market, "open_time", "open_ts", "openTime")
        ),
        "close_time_utc": parse_optional_utc(
            first_present(market, "close_time", "close_ts", "expiration_time", "closeTime")
        ),
        "resolution_rule": first_present(
            market,
            "settlement_rule",
            "rules_primary",
            "rules_secondary",
            "resolution_rule",
        ),
        "raw_source_file": source_file(raw_path),
    }


def _contract_row(
    market: dict[str, Any],
    raw_path: Path,
    context: dict[str, KalshiMarketConfig],
) -> dict[str, Any]:
    ticker = _ticker_from_payload(market)
    configured = context.get(ticker or "")
    candidate = (
        configured.candidate
        if configured
        else first_present(market, "yes_sub_title", "subtitle", "title") or ticker
    )
    status = first_present(market, "status", "market_status")

    return {
        "platform": "kalshi",
        "market_id": ticker,
        "contract_id": ticker,
        "candidate": candidate,
        "outcome_name": first_present(market, "yes_sub_title", "subtitle") or candidate,
        "ticker_or_token_id": ticker,
        "is_active": _is_active(status),
        "raw_source_file": source_file(raw_path),
    }


def _contract_row_from_config(market: KalshiMarketConfig) -> dict[str, Any]:
    return {
        "platform": "kalshi",
        "market_id": market.ticker,
        "contract_id": market.ticker,
        "candidate": market.candidate,
        "outcome_name": market.candidate,
        "ticker_or_token_id": market.ticker,
        "is_active": _is_active(market.market_status),
        "raw_source_file": "config/markets.yaml",
    }


def _candlestick_rows(
    raw_record: dict[str, Any],
    raw_path: Path,
    context: dict[str, KalshiMarketConfig],
) -> list[dict[str, Any]]:
    response = raw_record.get("response")
    rows: list[dict[str, Any]] = []
    for ticker, candle in _iter_candles(response):
        timestamp = parse_optional_utc(
            first_present(candle, "end_period_ts", "period_ts", "ts", "timestamp", "time")
        )
        if timestamp is None:
            continue
        configured = context.get(ticker)
        candidate = configured.candidate if configured else ticker
        best_bid = _candle_price(candle, "yes_bid", "bid")
        best_ask = _candle_price(candle, "yes_ask", "ask")
        last_trade_price = _candle_price(candle, "price", "last_price", "close")
        midpoint = _midpoint(best_bid, best_ask) or last_trade_price
        rows.append(
            {
                "timestamp_utc": timestamp,
                "platform": "kalshi",
                "market_id": ticker,
                "contract_id": ticker,
                "candidate": candidate,
                "best_bid": best_bid,
                "best_ask": best_ask,
                "midpoint": midpoint,
                "last_trade_price": last_trade_price,
                "spread": _spread(best_bid, best_ask),
                "volume": parse_number(first_present(candle, "volume", "volume_count")),
                "open_interest": parse_number(
                    first_present(candle, "open_interest", "openInterest")
                ),
                "source_endpoint": raw_record.get("endpoint"),
                "collection_time_utc": parse_optional_utc(raw_record.get("collection_time_utc")),
                "raw_source_file": source_file(raw_path),
            }
        )
    return rows


def _orderbook_row(
    raw_record: dict[str, Any],
    raw_path: Path,
    context: dict[str, KalshiMarketConfig],
) -> dict[str, Any] | None:
    response = raw_record.get("response")
    request = raw_record.get("request") if isinstance(raw_record.get("request"), dict) else {}
    ticker = _ticker_from_payload(response if isinstance(response, dict) else {})
    if not ticker:
        ticker = _ticker_from_path(request.get("path"))
    if not ticker:
        return None

    orderbook = response.get("orderbook", response) if isinstance(response, dict) else {}
    yes_levels = _levels_from_orderbook(orderbook, "yes")
    no_levels = _levels_from_orderbook(orderbook, "no")
    best_bid = max((price for price, _size in yes_levels), default=None)
    best_no_bid = max((price for price, _size in no_levels), default=None)
    best_ask = 1 - best_no_bid if best_no_bid is not None else None
    timestamp = parse_optional_utc(
        first_present(orderbook, "timestamp", "ts") if isinstance(orderbook, dict) else None
    ) or parse_optional_utc(raw_record.get("collection_time_utc"))
    configured = context.get(ticker)

    return {
        "timestamp_utc": timestamp,
        "platform": "kalshi",
        "market_id": ticker,
        "contract_id": ticker,
        "candidate": configured.candidate if configured else ticker,
        "best_bid": best_bid,
        "best_ask": best_ask,
        "midpoint": _midpoint(best_bid, best_ask),
        "last_trade_price": None,
        "spread": _spread(best_bid, best_ask),
        "volume": None,
        "open_interest": None,
        "source_endpoint": raw_record.get("endpoint"),
        "collection_time_utc": parse_optional_utc(raw_record.get("collection_time_utc")),
        "raw_source_file": source_file(raw_path),
    }


def _trade_rows(
    raw_record: dict[str, Any],
    raw_path: Path,
    context: dict[str, KalshiMarketConfig],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for trade in list_from_payload(raw_record.get("response"), "trades"):
        if not isinstance(trade, dict):
            continue
        ticker = _ticker_from_payload(trade)
        configured = context.get(ticker or "")
        timestamp = parse_optional_utc(
            first_present(trade, "created_time", "created_ts", "ts", "timestamp", "time")
        )
        rows.append(
            {
                "timestamp_utc": timestamp,
                "platform": "kalshi",
                "market_id": ticker,
                "contract_id": ticker,
                "candidate": configured.candidate if configured else ticker,
                "trade_price": parse_price(
                    first_present(trade, "yes_price", "price", "trade_price")
                ),
                "trade_size": parse_number(first_present(trade, "count", "quantity", "size")),
                "trade_side": first_present(trade, "taker_side", "side", "trade_side"),
                "trade_id": str(first_present(trade, "trade_id", "id") or ""),
                "raw_source_file": source_file(raw_path),
            }
        )
    return rows


def _iter_candles(response: Any) -> list[tuple[str, dict[str, Any]]]:
    if not isinstance(response, dict):
        return []
    if isinstance(response.get("candlesticks"), dict):
        return [
            (str(ticker), candle)
            for ticker, candles in response["candlesticks"].items()
            if isinstance(candles, list)
            for candle in candles
            if isinstance(candle, dict)
        ]

    rows: list[tuple[str, dict[str, Any]]] = []
    for market_payload in list_from_payload(response, "markets", "market_candlesticks"):
        if not isinstance(market_payload, dict):
            continue
        ticker = _ticker_from_payload(market_payload)
        for candle in list_from_payload(market_payload, "candlesticks", "candles"):
            if isinstance(candle, dict) and ticker:
                rows.append((ticker, candle))
    for candle in list_from_payload(response, "candlesticks", "candles"):
        if isinstance(candle, dict):
            ticker = _ticker_from_payload(candle)
            if ticker:
                rows.append((ticker, candle))
    return rows


def _candle_price(candle: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        value = candle.get(key)
        if isinstance(value, dict):
            price = parse_price(
                first_present(value, "close", "close_dollars", "close_cents", "price")
            )
            if price is not None:
                return price
        else:
            price = parse_price(value)
            if price is not None:
                return price
    return None


def _levels_from_orderbook(orderbook: Any, side: str) -> list[tuple[float, float | None]]:
    if not isinstance(orderbook, dict):
        return []
    candidates = [
        orderbook.get(side),
        orderbook.get(f"{side}_dollars"),
        orderbook.get(f"{side}_cents"),
    ]
    for value in candidates:
        if isinstance(value, list):
            return [_level_tuple(level) for level in value if _level_tuple(level)[0] is not None]
    return []


def _level_tuple(level: Any) -> tuple[float | None, float | None]:
    if isinstance(level, dict):
        return (
            parse_price(first_present(level, "price", "yes_price", "no_price")),
            parse_number(first_present(level, "quantity", "size", "count")),
        )
    if isinstance(level, list | tuple) and level:
        price = parse_price(level[0])
        size = parse_number(level[1]) if len(level) > 1 else None
        return price, size
    return None, None


def _ticker_from_payload(payload: dict[str, Any]) -> str | None:
    value = first_present(
        payload,
        "ticker",
        "market_ticker",
        "marketTicker",
        "market_id",
        "marketId",
    )
    return str(value) if value is not None else None


def _ticker_from_path(path: Any) -> str | None:
    if not isinstance(path, str):
        return None
    parts = path.strip("/").split("/")
    if len(parts) >= 3 and parts[0] == "markets" and parts[-1] == "orderbook":
        return parts[1]
    return None


def _midpoint(bid: float | None, ask: float | None) -> float | None:
    if bid is None or ask is None:
        return None
    return round((bid + ask) / 2, 10)


def _spread(bid: float | None, ask: float | None) -> float | None:
    if bid is None or ask is None:
        return None
    return round(ask - bid, 10)


def _is_active(status: Any) -> bool:
    if status is None:
        return True
    return str(status).lower() in {"active", "open", "opened", "trading"}


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    args = build_parser().parse_args(argv)
    raw_dir = Path(args.raw_dir)
    if not has_raw_archives(raw_dir):
        LOGGER.info("No raw Kalshi archives found under %s. Nothing to normalize.", raw_dir)
        return 0

    config = load_project_config(args.config_path)
    frames = normalize_kalshi(raw_dir=raw_dir, clean_dir=Path(args.clean_dir), config=config)
    LOGGER.info(
        "Normalized Kalshi rows: markets=%s contracts=%s price_snapshots=%s trades=%s",
        len(frames["markets"]),
        len(frames["contracts"]),
        len(frames["price_snapshots"]),
        len(frames["trades"]),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
