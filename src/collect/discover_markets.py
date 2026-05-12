"""Discover market identifiers and write reviewable project config entries."""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from src.common.config import (DEFAULT_CONFIG_PATH, CandidateConfig,
                               KalshiConfig, KalshiMarketConfig,
                               PolymarketConfig, PolymarketMarketConfig,
                               ProjectConfig, RuntimeSettings,
                               load_project_config, load_runtime_settings,
                               project_config_to_dict, write_project_config)
from src.common.logging import configure_logging, get_logger

DEFAULT_QUERY = "los angeles mayor"
KALSHI_MARKET_URL_TEMPLATE = "https://kalshi.com/markets/{ticker}"
POLYMARKET_EVENT_URL_TEMPLATE = "https://polymarket.com/event/{slug}"
LOGGER = get_logger(__name__)


@dataclass(frozen=True)
class DiscoveryResult:
    config: ProjectConfig
    kalshi_matches: int
    polymarket_matches: int


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Discover Kalshi and Polymarket market identifiers for review in "
            "config/markets.yaml. This command does not write clean analysis data."
        )
    )
    parser.add_argument("--query", default=DEFAULT_QUERY, help="Local text filter for market discovery.")
    parser.add_argument(
        "--platform",
        choices=("all", "kalshi", "polymarket"),
        default="all",
        help="Platform to discover.",
    )
    parser.add_argument(
        "--config-path",
        default=str(DEFAULT_CONFIG_PATH),
        help="YAML config path to read and optionally update.",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="Write discovered records with reviewed=false. Without this, print YAML only.",
    )
    parser.add_argument(
        "--kalshi-event-ticker",
        help="Optional Kalshi event ticker filter for GET /markets.",
    )
    parser.add_argument(
        "--polymarket-slug",
        help="Optional Polymarket event slug for direct Gamma API lookup.",
    )
    parser.add_argument(
        "--include-closed",
        action="store_true",
        help="Include closed/inactive markets where supported.",
    )
    parser.add_argument("--limit", type=int, default=100, help="Maximum records per API page.")
    parser.add_argument("--max-pages", type=int, default=3, help="Maximum pages per platform.")
    return parser


def discover_project_markets(
    *,
    config: ProjectConfig,
    settings: RuntimeSettings,
    query: str = DEFAULT_QUERY,
    platform: str = "all",
    kalshi_event_ticker: str | None = None,
    polymarket_slug: str | None = None,
    include_closed: bool = False,
    limit: int = 100,
    max_pages: int = 3,
    client: httpx.Client | None = None,
    discovered_at_utc: str | None = None,
) -> DiscoveryResult:
    """Discover platform market IDs and merge them into a project config."""

    if limit < 1:
        raise ValueError("limit must be positive")
    if max_pages < 1:
        raise ValueError("max_pages must be positive")

    timestamp = discovered_at_utc or datetime.now(UTC).isoformat().replace("+00:00", "Z")
    owns_client = client is None
    http_client = client or httpx.Client(timeout=settings.request_timeout_seconds)

    try:
        kalshi_markets: list[KalshiMarketConfig] = []
        polymarket_markets: list[PolymarketMarketConfig] = []

        if platform in ("all", "kalshi"):
            kalshi_markets = discover_kalshi_markets(
                http_client,
                settings=settings,
                query=query,
                event_ticker=kalshi_event_ticker or config.kalshi.event_ticker,
                include_closed=include_closed,
                limit=limit,
                max_pages=max_pages,
                discovered_at_utc=timestamp,
            )

        if platform in ("all", "polymarket"):
            polymarket_markets = discover_polymarket_markets(
                http_client,
                settings=settings,
                query=query,
                event_slug=polymarket_slug or config.polymarket.event_slug,
                include_closed=include_closed,
                limit=limit,
                max_pages=max_pages,
                discovered_at_utc=timestamp,
            )
    finally:
        if owns_client:
            http_client.close()

    merged = merge_discovered_markets(
        config,
        kalshi_markets=kalshi_markets,
        polymarket_markets=polymarket_markets,
    )

    return DiscoveryResult(
        config=merged,
        kalshi_matches=len(kalshi_markets),
        polymarket_matches=len(polymarket_markets),
    )


def discover_kalshi_markets(
    client: httpx.Client,
    *,
    settings: RuntimeSettings,
    query: str,
    event_ticker: str | None = None,
    include_closed: bool = False,
    limit: int = 100,
    max_pages: int = 3,
    discovered_at_utc: str,
) -> list[KalshiMarketConfig]:
    """Discover Kalshi markets through the public GET /markets endpoint."""

    base_url = settings.kalshi_api_base_url.rstrip("/")
    cursor: str | None = None
    matches: list[KalshiMarketConfig] = []

    for _page_number in range(max_pages):
        params: dict[str, Any] = {"limit": min(limit, 1000)}
        if cursor:
            params["cursor"] = cursor
        if event_ticker:
            params["event_ticker"] = event_ticker
        if not include_closed:
            params["status"] = "open"

        response = client.get(f"{base_url}/markets", params=params)
        response.raise_for_status()
        payload = response.json()
        markets = payload.get("markets", [])
        if not isinstance(markets, list):
            raise ValueError("Kalshi /markets response did not contain a markets list")

        for market in markets:
            if not isinstance(market, dict) or not _matches_query(market, query):
                continue
            matches.append(_kalshi_market_from_payload(market, query, discovered_at_utc))

        cursor = payload.get("cursor") or None
        if not cursor:
            break

    return _dedupe_kalshi_markets(matches)


def discover_polymarket_markets(
    client: httpx.Client,
    *,
    settings: RuntimeSettings,
    query: str,
    event_slug: str | None = None,
    include_closed: bool = False,
    limit: int = 100,
    max_pages: int = 3,
    discovered_at_utc: str,
) -> list[PolymarketMarketConfig]:
    """Discover Polymarket markets through public Gamma API event endpoints."""

    base_url = settings.polymarket_gamma_api_base_url.rstrip("/")

    if event_slug:
        response = client.get(f"{base_url}/events", params={"slug": event_slug})
        response.raise_for_status()
        payload = response.json()
        events = payload if isinstance(payload, list) else [payload]
    else:
        events = []
        for page_number in range(max_pages):
            params: dict[str, Any] = {
                "limit": limit,
                "offset": page_number * limit,
                "order": "volume_24hr",
                "ascending": "false",
            }
            if not include_closed:
                params.update({"active": "true", "closed": "false"})

            response = client.get(f"{base_url}/events", params=params)
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, list):
                raise ValueError("Polymarket /events response did not contain a list")
            events.extend(payload)
            if len(payload) < limit:
                break

    matches: list[PolymarketMarketConfig] = []
    for event in events:
        if not isinstance(event, dict):
            continue
        if event_slug is None and not _matches_query(event, query):
            market_payloads = event.get("markets", [])
            if not any(isinstance(market, dict) and _matches_query(market, query) for market in market_payloads):
                continue
        matches.extend(_polymarket_markets_from_event(event, query, discovered_at_utc))

    return _dedupe_polymarket_markets(matches)


def merge_discovered_markets(
    config: ProjectConfig,
    *,
    kalshi_markets: list[KalshiMarketConfig],
    polymarket_markets: list[PolymarketMarketConfig],
) -> ProjectConfig:
    """Merge discovered platform records into an existing config."""

    kalshi_by_key = {_kalshi_key(market): market for market in config.kalshi.markets}
    for market in kalshi_markets:
        key = _kalshi_key(market)
        existing = kalshi_by_key.get(key)
        if existing and existing.reviewed:
            continue
        kalshi_by_key[key] = market

    polymarket_by_key = {
        _polymarket_key(market): market for market in config.polymarket.markets
    }
    for market in polymarket_markets:
        key = _polymarket_key(market)
        existing = polymarket_by_key.get(key)
        if existing and existing.reviewed:
            continue
        polymarket_by_key[key] = market

    candidates = _merge_candidates(
        config.candidates,
        [market.candidate for market in kalshi_markets],
        [market.candidate for market in polymarket_markets],
    )

    kalshi_event_ticker = config.kalshi.event_ticker or _common_value(
        [market.event_ticker for market in kalshi_markets]
    )
    polymarket_event_slug = config.polymarket.event_slug or _common_value(
        [market.event_slug for market in polymarket_markets]
    )

    return ProjectConfig(
        candidates=candidates,
        kalshi=KalshiConfig(
            event_ticker=kalshi_event_ticker,
            markets=sorted(kalshi_by_key.values(), key=lambda market: (market.candidate, market.ticker or "")),
        ),
        polymarket=PolymarketConfig(
            event_slug=polymarket_event_slug,
            markets=sorted(
                polymarket_by_key.values(),
                key=lambda market: (market.candidate, market.market_id or "", market.token_id or ""),
            ),
        ),
        events=config.events,
    )


def _kalshi_market_from_payload(
    market: dict[str, Any],
    query: str,
    discovered_at_utc: str,
) -> KalshiMarketConfig:
    ticker = _string_or_none(market.get("ticker"))
    title = _string_or_none(market.get("title"))
    candidate = (
        _string_or_none(market.get("yes_sub_title"))
        or _string_or_none(market.get("subtitle"))
        or _infer_candidate_from_text(title or ticker or "Unknown")
    )

    return KalshiMarketConfig(
        candidate=candidate,
        ticker=ticker,
        market_id=ticker,
        event_ticker=_string_or_none(market.get("event_ticker")),
        market_title=title,
        market_status=_string_or_none(market.get("status")),
        market_url=KALSHI_MARKET_URL_TEMPLATE.format(ticker=ticker) if ticker else None,
        discovered_at_utc=discovered_at_utc,
        discovery_query=query,
        reviewed=False,
    )


def _polymarket_markets_from_event(
    event: dict[str, Any],
    query: str,
    discovered_at_utc: str,
) -> list[PolymarketMarketConfig]:
    event_id = _string_or_none(event.get("id"))
    event_slug = _string_or_none(event.get("slug"))
    markets = event.get("markets") or []
    if not isinstance(markets, list):
        return []

    discovered: list[PolymarketMarketConfig] = []
    for market in markets:
        if not isinstance(market, dict):
            continue
        discovered.extend(
            _polymarket_markets_from_market(
                market,
                event_id=event_id,
                event_slug=event_slug,
                query=query,
                discovered_at_utc=discovered_at_utc,
            )
        )
    return discovered


def _polymarket_markets_from_market(
    market: dict[str, Any],
    *,
    event_id: str | None,
    event_slug: str | None,
    query: str,
    discovered_at_utc: str,
) -> list[PolymarketMarketConfig]:
    outcomes = _parse_json_list(market.get("outcomes"))
    token_ids = _parse_json_list(market.get("clobTokenIds") or market.get("clob_token_ids"))
    if not outcomes or not token_ids:
        return []

    market_id = _string_or_none(market.get("id"))
    question = _string_or_none(market.get("question")) or _string_or_none(market.get("title"))
    market_slug = _string_or_none(market.get("slug"))
    condition_id = _string_or_none(market.get("conditionId") or market.get("condition_id"))
    market_url = POLYMARKET_EVENT_URL_TEMPLATE.format(slug=event_slug) if event_slug else None

    if _is_binary_yes_no(outcomes):
        yes_index = next(
            (index for index, outcome in enumerate(outcomes) if str(outcome).lower() == "yes"),
            0,
        )
        if yes_index >= len(token_ids):
            return []
        return [
            PolymarketMarketConfig(
                candidate=_infer_candidate_from_text(question or market_slug or "Unknown"),
                token_id=str(token_ids[yes_index]),
                market_id=market_id,
                condition_id=condition_id,
                event_id=event_id,
                event_slug=event_slug,
                market_slug=market_slug,
                question=question,
                outcome_name=str(outcomes[yes_index]),
                market_url=market_url,
                discovered_at_utc=discovered_at_utc,
                discovery_query=query,
                reviewed=False,
            )
        ]

    records: list[PolymarketMarketConfig] = []
    for outcome, token_id in zip(outcomes, token_ids, strict=False):
        records.append(
            PolymarketMarketConfig(
                candidate=str(outcome),
                token_id=str(token_id),
                market_id=market_id,
                condition_id=condition_id,
                event_id=event_id,
                event_slug=event_slug,
                market_slug=market_slug,
                question=question,
                outcome_name=str(outcome),
                market_url=market_url,
                discovered_at_utc=discovered_at_utc,
                discovery_query=query,
                reviewed=False,
            )
        )
    return records


def _matches_query(payload: dict[str, Any], query: str) -> bool:
    normalized_query = _normalize_text(query)
    if not normalized_query:
        return True

    text_parts: list[str] = []
    for key in (
        "title",
        "subtitle",
        "yes_sub_title",
        "no_sub_title",
        "question",
        "slug",
        "ticker",
        "event_ticker",
    ):
        value = payload.get(key)
        if value is not None:
            text_parts.append(str(value))

    normalized_text = _normalize_text(" ".join(text_parts))
    if normalized_query in normalized_text:
        return True

    text_terms = set(normalized_text.split())
    for query_terms in _query_term_variants(normalized_query):
        if all(_term_matches(term, text_terms) for term in query_terms):
            return True
    return False


def _parse_json_list(value: Any) -> list[Any]:
    if value is None:
        return []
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


def _infer_candidate_from_text(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip(" ?")
    patterns = [
        r"^will\s+(.+?)\s+win\b",
        r"^will\s+(.+?)\s+be\b",
        r"^(.+?)\s+to\s+win\b",
    ]
    for pattern in patterns:
        match = re.search(pattern, cleaned, flags=re.IGNORECASE)
        if match:
            return match.group(1).strip(" ?")
    return cleaned


def _normalize_text(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def _query_term_variants(normalized_query: str) -> list[list[str]]:
    terms = normalized_query.split()
    variants = [terms]
    if "los" in terms and "angeles" in terms:
        variants.append([term for term in terms if term not in {"los", "angeles"}] + ["la"])
    return variants


def _term_matches(query_term: str, text_terms: set[str]) -> bool:
    if query_term in text_terms:
        return True
    if len(query_term) < 4:
        return False
    return any(
        text_term.startswith(query_term)
        or (len(text_term) >= 4 and query_term.startswith(text_term))
        for text_term in text_terms
    )


def _string_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _dedupe_kalshi_markets(markets: list[KalshiMarketConfig]) -> list[KalshiMarketConfig]:
    by_key = {_kalshi_key(market): market for market in markets}
    return list(by_key.values())


def _dedupe_polymarket_markets(
    markets: list[PolymarketMarketConfig],
) -> list[PolymarketMarketConfig]:
    by_key = {_polymarket_key(market): market for market in markets}
    return list(by_key.values())


def _kalshi_key(market: KalshiMarketConfig) -> str:
    return market.ticker or f"{market.event_ticker}:{market.candidate}"


def _polymarket_key(market: PolymarketMarketConfig) -> str:
    return market.token_id or f"{market.market_id}:{market.candidate}:{market.outcome_name}"


def _merge_candidates(
    existing_candidates: list[CandidateConfig],
    *candidate_groups: list[str],
) -> list[CandidateConfig]:
    by_name = {candidate.name: candidate for candidate in existing_candidates}
    for group in candidate_groups:
        for name in group:
            if name and name not in by_name:
                by_name[name] = CandidateConfig(name=name)
    return sorted(by_name.values(), key=lambda candidate: candidate.name)


def _common_value(values: list[str | None]) -> str | None:
    non_empty = {value for value in values if value}
    return next(iter(non_empty)) if len(non_empty) == 1 else None


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    args = build_parser().parse_args(argv)
    config_path = Path(args.config_path)
    config = load_project_config(config_path)
    settings = load_runtime_settings()

    try:
        result = discover_project_markets(
            config=config,
            settings=settings,
            query=args.query,
            platform=args.platform,
            kalshi_event_ticker=args.kalshi_event_ticker,
            polymarket_slug=args.polymarket_slug,
            include_closed=args.include_closed,
            limit=args.limit,
            max_pages=args.max_pages,
        )
    except httpx.HTTPStatusError as error:
        LOGGER.error("Discovery request failed: %s", error)
        return 1
    except httpx.HTTPError as error:
        LOGGER.error("Discovery request failed: %s", error)
        return 1

    payload = project_config_to_dict(result.config)
    if args.write:
        write_project_config(result.config, config_path)
        print(
            f"Wrote {config_path} with {result.kalshi_matches} Kalshi and "
            f"{result.polymarket_matches} Polymarket discovered records. "
            "Review entries with reviewed=false before treating them as canonical.",
            file=sys.stderr,
        )
    else:
        import yaml

        yaml.safe_dump(payload, sys.stdout, sort_keys=False)
        print(
            f"Previewed {result.kalshi_matches} Kalshi and {result.polymarket_matches} "
            "Polymarket discovered records. Re-run with --write to update config.",
            file=sys.stderr,
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
