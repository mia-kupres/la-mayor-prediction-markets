"""Normalize raw Polymarket API archives into shared clean Parquet tables."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd

from src.common.config import (DEFAULT_CONFIG_PATH, PolymarketMarketConfig,
                               ProjectConfig, load_project_config)
from src.common.logging import configure_logging, get_logger
from src.transform.common import dedupe_frame, first_present, frame_for_schema
from src.transform.common import has_raw_archives as common_has_raw_archives
from src.transform.common import (iter_raw_records, list_from_payload,
                                  parse_number, parse_optional_utc,
                                  parse_price, source_file,
                                  write_platform_clean_tables)

RAW_DIR = Path("data/raw/polymarket")
CLEAN_DIR = Path("data/clean")
LOGGER = get_logger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Normalize raw Polymarket archives.")
    parser.add_argument("--raw-dir", default=str(RAW_DIR))
    parser.add_argument("--clean-dir", default=str(CLEAN_DIR))
    parser.add_argument("--config-path", default=str(DEFAULT_CONFIG_PATH))
    return parser


def has_raw_archives(raw_dir: Path = RAW_DIR) -> bool:
    return common_has_raw_archives(raw_dir)


def normalize_polymarket(
    *,
    raw_dir: Path = RAW_DIR,
    clean_dir: Path = CLEAN_DIR,
    config: ProjectConfig | None = None,
) -> dict[str, pd.DataFrame]:
    """Normalize Polymarket raw wrapper archives into clean DataFrames and Parquet files."""

    project_config = config or load_project_config()
    context = _build_context(project_config)
    rows = {
        "markets": [],
        "contracts": [],
        "price_snapshots": [],
        "trades": [],
    }

    for configured_market in project_config.polymarket.markets:
        if configured_market.token_id:
            rows["contracts"].append(_contract_row_from_config(configured_market))

    for path, raw_record in iter_raw_records(raw_dir):
        endpoint = raw_record.get("endpoint")
        if endpoint == "markets":
            for event in _event_payloads(raw_record.get("response")):
                rows["markets"].extend(_market_rows_from_event(event, path, context))
                rows["contracts"].extend(_contract_rows_from_event(event, path, context))
        elif endpoint == "prices_history":
            rows["price_snapshots"].extend(
                _price_history_rows(raw_record, path, context)
            )
        elif endpoint == "orderbooks":
            rows["price_snapshots"].extend(_orderbook_rows(raw_record, path, context))
        elif endpoint == "trades":
            rows["trades"].extend(_trade_rows(raw_record, path, context))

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

    write_platform_clean_tables(platform="polymarket", clean_dir=clean_dir, tables=frames)
    return frames


def _build_context(config: ProjectConfig) -> dict[str, dict[str, PolymarketMarketConfig]]:
    by_token = {
        market.token_id: market
        for market in config.polymarket.markets
        if market.token_id is not None
    }
    by_market = {
        market.market_id: market
        for market in config.polymarket.markets
        if market.market_id is not None
    }
    by_condition = {
        market.condition_id: market
        for market in config.polymarket.markets
        if market.condition_id is not None
    }
    return {"token": by_token, "market": by_market, "condition": by_condition}


def _event_payloads(response: Any) -> list[dict[str, Any]]:
    if isinstance(response, list):
        return [event for event in response if isinstance(event, dict)]
    if isinstance(response, dict):
        return [response]
    return []


def _market_rows_from_event(
    event: dict[str, Any],
    raw_path: Path,
    context: dict[str, dict[str, PolymarketMarketConfig]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    event_id = _string_or_none(first_present(event, "id", "event_id"))
    event_slug = _string_or_none(first_present(event, "slug", "event_slug"))
    for market in list_from_payload(event, "markets"):
        if not isinstance(market, dict):
            continue
        market_id = _market_id(market)
        configured = _configured_for_market(market, context)
        if _filter_to_configured_markets(context) and configured is None:
            continue
        question = first_present(market, "question", "title") or (
            configured.question if configured else None
        )
        rows.append(
            {
                "platform": "polymarket",
                "market_id": market_id,
                "event_id": event_id or (configured.event_id if configured else None),
                "market_title": question,
                "market_url": (configured.market_url if configured else None)
                or (f"https://polymarket.com/event/{event_slug}" if event_slug else None),
                "market_status": _market_status(market),
                "open_time_utc": parse_optional_utc(
                    first_present(market, "startDate", "start_date", "createdAt", "created_at")
                ),
                "close_time_utc": parse_optional_utc(
                    first_present(market, "endDate", "end_date", "endDateIso", "end_date_iso")
                ),
                "resolution_rule": first_present(
                    market, "resolutionSource", "resolution_source", "rules", "description"
                ),
                "raw_source_file": source_file(raw_path),
            }
        )
    return rows


def _contract_rows_from_event(
    event: dict[str, Any],
    raw_path: Path,
    context: dict[str, dict[str, PolymarketMarketConfig]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    event_id = _string_or_none(first_present(event, "id", "event_id"))
    event_slug = _string_or_none(first_present(event, "slug", "event_slug"))
    for market in list_from_payload(event, "markets"):
        if not isinstance(market, dict):
            continue
        outcomes = _parse_json_list(first_present(market, "outcomes"))
        token_ids = _parse_json_list(first_present(market, "clobTokenIds", "clob_token_ids"))
        market_id = _market_id(market)
        condition_id = _string_or_none(first_present(market, "conditionId", "condition_id"))
        for outcome, token_id in zip(outcomes, token_ids, strict=False):
            token_text = str(token_id)
            configured = context["token"].get(token_text)
            if _filter_to_configured_markets(context) and configured is None:
                continue
            candidate = configured.candidate if configured else str(outcome)
            if _is_binary_yes_no(outcomes) and str(outcome).lower() != "yes":
                continue
            rows.append(
                {
                    "platform": "polymarket",
                    "market_id": market_id,
                    "contract_id": token_text,
                    "candidate": candidate,
                    "outcome_name": str(outcome),
                    "ticker_or_token_id": token_text,
                    "is_active": not bool(first_present(market, "closed"))
                    and bool(first_present(market, "active", "enableOrderBook", "enable_order_book") is not False),
                    "raw_source_file": source_file(raw_path),
                }
            )
            if configured and (configured.event_id is None or configured.event_slug is None):
                configured.model_copy(update={"event_id": event_id, "event_slug": event_slug})
    return rows


def _contract_row_from_config(market: PolymarketMarketConfig) -> dict[str, Any]:
    return {
        "platform": "polymarket",
        "market_id": market.market_id,
        "contract_id": market.token_id,
        "candidate": market.candidate,
        "outcome_name": market.outcome_name or market.candidate,
        "ticker_or_token_id": market.token_id,
        "is_active": True,
        "raw_source_file": "config/markets.yaml",
    }


def _price_history_rows(
    raw_record: dict[str, Any],
    raw_path: Path,
    context: dict[str, dict[str, PolymarketMarketConfig]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for token_id, points in _iter_price_history(raw_record.get("response")):
        configured = context["token"].get(token_id)
        if _filter_to_configured_markets(context) and configured is None:
            continue
        for point in points:
            if not isinstance(point, dict):
                continue
            timestamp = parse_optional_utc(
                first_present(point, "t", "timestamp", "time", "ts")
            )
            price = parse_price(first_present(point, "p", "price", "value"))
            if timestamp is None or price is None:
                continue
            rows.append(
                {
                    "timestamp_utc": timestamp,
                    "platform": "polymarket",
                    "market_id": configured.market_id if configured else None,
                    "contract_id": token_id,
                    "candidate": configured.candidate if configured else token_id,
                    "best_bid": None,
                    "best_ask": None,
                    "midpoint": price,
                    "last_trade_price": price,
                    "spread": None,
                    "volume": parse_number(first_present(point, "volume", "size")),
                    "open_interest": None,
                    "source_endpoint": raw_record.get("endpoint"),
                    "collection_time_utc": parse_optional_utc(raw_record.get("collection_time_utc")),
                    "raw_source_file": source_file(raw_path),
                }
            )
    return rows


def _orderbook_rows(
    raw_record: dict[str, Any],
    raw_path: Path,
    context: dict[str, dict[str, PolymarketMarketConfig]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for book in _book_payloads(raw_record.get("response")):
        token_id = _string_or_none(
            first_present(book, "asset_id", "token_id", "market", "assetId")
        )
        if not token_id:
            continue
        configured = context["token"].get(token_id)
        if _filter_to_configured_markets(context) and configured is None:
            continue
        best_bid = _best_level_price(book, "bids", maximum=True)
        best_ask = _best_level_price(book, "asks", maximum=False)
        rows.append(
            {
                "timestamp_utc": parse_optional_utc(
                    first_present(book, "timestamp", "ts")
                )
                or parse_optional_utc(raw_record.get("collection_time_utc")),
                "platform": "polymarket",
                "market_id": configured.market_id if configured else None,
                "contract_id": token_id,
                "candidate": configured.candidate if configured else token_id,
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
        )
    return rows


def _trade_rows(
    raw_record: dict[str, Any],
    raw_path: Path,
    context: dict[str, dict[str, PolymarketMarketConfig]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for trade in list_from_payload(raw_record.get("response"), "trades"):
        if not isinstance(trade, dict):
            continue
        token_id = _string_or_none(
            first_present(trade, "asset", "asset_id", "token_id", "outcomeAssetId")
        )
        condition_id = _string_or_none(first_present(trade, "market", "conditionId"))
        configured = (
            context["token"].get(token_id or "")
            or context["condition"].get(condition_id or "")
        )
        if _filter_to_configured_markets(context) and configured is None:
            continue
        timestamp = parse_optional_utc(
            first_present(trade, "timestamp", "time", "createdAt", "created_at")
        )
        rows.append(
            {
                "timestamp_utc": timestamp,
                "platform": "polymarket",
                "market_id": configured.market_id if configured else condition_id,
                "contract_id": configured.token_id if configured else token_id,
                "candidate": configured.candidate if configured else token_id or condition_id,
                "trade_price": parse_price(first_present(trade, "price", "trade_price")),
                "trade_size": parse_number(first_present(trade, "size", "amount", "quantity")),
                "trade_side": first_present(trade, "side", "outcome"),
                "trade_id": str(
                    first_present(trade, "id", "transactionHash", "transaction_hash", "hash")
                    or ""
                ),
                "raw_source_file": source_file(raw_path),
            }
        )
    return rows


def _iter_price_history(response: Any) -> list[tuple[str, list[Any]]]:
    if not isinstance(response, dict):
        return []

    candidates = response.get("history", response.get("prices", response))
    if not isinstance(candidates, dict):
        return []

    rows: list[tuple[str, list[Any]]] = []
    for token_id, payload in candidates.items():
        if isinstance(payload, dict):
            points = list_from_payload(payload, "history", "prices")
        elif isinstance(payload, list):
            points = payload
        else:
            points = []
        rows.append((str(token_id), points))
    return rows


def _book_payloads(response: Any) -> list[dict[str, Any]]:
    if isinstance(response, list):
        return [book for book in response if isinstance(book, dict)]
    if isinstance(response, dict):
        books = list_from_payload(response, "books", "orderbooks")
        if books:
            return [book for book in books if isinstance(book, dict)]
        return [response]
    return []


def _best_level_price(book: dict[str, Any], side: str, *, maximum: bool) -> float | None:
    levels = list_from_payload(book, side)
    prices = []
    for level in levels:
        if isinstance(level, dict):
            price = parse_price(first_present(level, "price", "p"))
        elif isinstance(level, list | tuple) and level:
            price = parse_price(level[0])
        else:
            price = None
        if price is not None:
            prices.append(price)
    if not prices:
        return None
    return max(prices) if maximum else min(prices)


def _configured_for_market(
    market: dict[str, Any],
    context: dict[str, dict[str, PolymarketMarketConfig]],
) -> PolymarketMarketConfig | None:
    market_id = _market_id(market)
    condition_id = _string_or_none(first_present(market, "conditionId", "condition_id"))
    configured = context["market"].get(market_id or "") or context["condition"].get(
        condition_id or ""
    )
    if configured:
        return configured
    token_ids = _parse_json_list(first_present(market, "clobTokenIds", "clob_token_ids"))
    for token_id in token_ids:
        configured = context["token"].get(str(token_id))
        if configured:
            return configured
    return None


def _filter_to_configured_markets(
    context: dict[str, dict[str, PolymarketMarketConfig]],
) -> bool:
    return bool(context["token"] or context["market"] or context["condition"])


def _market_id(market: dict[str, Any]) -> str | None:
    return _string_or_none(first_present(market, "id", "market_id"))


def _market_status(market: dict[str, Any]) -> str | None:
    if first_present(market, "closed") is True:
        return "closed"
    if first_present(market, "active") is True:
        return "active"
    return _string_or_none(first_present(market, "status"))


def _parse_json_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return []
        return parsed if isinstance(parsed, list) else []
    return []


def _is_binary_yes_no(outcomes: list[Any]) -> bool:
    return {str(outcome).lower() for outcome in outcomes} == {"yes", "no"}


def _string_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _midpoint(bid: float | None, ask: float | None) -> float | None:
    if bid is None or ask is None:
        return None
    return round((bid + ask) / 2, 10)


def _spread(bid: float | None, ask: float | None) -> float | None:
    if bid is None or ask is None:
        return None
    return round(ask - bid, 10)


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    args = build_parser().parse_args(argv)
    raw_dir = Path(args.raw_dir)
    if not has_raw_archives(raw_dir):
        LOGGER.info("No raw Polymarket archives found under %s. Nothing to normalize.", raw_dir)
        return 0

    config = load_project_config(args.config_path)
    frames = normalize_polymarket(raw_dir=raw_dir, clean_dir=Path(args.clean_dir), config=config)
    LOGGER.info(
        "Normalized Polymarket rows: markets=%s contracts=%s price_snapshots=%s trades=%s",
        len(frames["markets"]),
        len(frames["contracts"]),
        len(frames["price_snapshots"]),
        len(frames["trades"]),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
