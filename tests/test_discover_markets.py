"""Tests for market discovery and config update helpers."""

from __future__ import annotations

import json

import httpx

from src.collect.discover_markets import (_matches_query,
                                          discover_kalshi_markets,
                                          discover_polymarket_markets,
                                          discover_project_markets,
                                          merge_discovered_markets)
from src.common.config import (KalshiMarketConfig, PolymarketMarketConfig,
                               ProjectConfig, RuntimeSettings)

DISCOVERED_AT = "2026-05-12T00:00:00Z"


def _client_for(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_query_matcher_allows_la_alias_without_short_token_false_positive() -> None:
    assert _matches_query(
        {"title": "Will Karen Bass win the LA mayoral election?"},
        "los angeles mayor",
    )
    assert not _matches_query(
        {"title": "yes Los Angeles D, yes New York M"},
        "los angeles mayor",
    )


def test_discover_kalshi_markets_filters_and_paginates() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        cursor = request.url.params.get("cursor")
        if cursor == "next":
            return httpx.Response(
                200,
                json={
                    "markets": [
                        {
                            "ticker": "KXMAYORLA-26-BASS",
                            "event_ticker": "KXMAYORLA-26",
                            "title": "Will Karen Bass win the LA mayoral election?",
                            "yes_sub_title": "Karen Bass",
                            "status": "active",
                        }
                    ],
                    "cursor": "",
                },
            )
        return httpx.Response(
            200,
            json={
                "markets": [
                    {
                        "ticker": "KXOTHER",
                        "event_ticker": "KXOTHER",
                        "title": "Will it rain in New York?",
                        "yes_sub_title": "Rain",
                        "status": "active",
                    }
                ],
                "cursor": "next",
            },
        )

    settings = RuntimeSettings(kalshi_api_base_url="https://kalshi.test/trade-api/v2")

    markets = discover_kalshi_markets(
        _client_for(handler),
        settings=settings,
        query="los angeles mayor",
        limit=100,
        max_pages=2,
        discovered_at_utc=DISCOVERED_AT,
    )

    assert len(markets) == 1
    assert markets[0].candidate == "Karen Bass"
    assert markets[0].ticker == "KXMAYORLA-26-BASS"
    assert markets[0].event_ticker == "KXMAYORLA-26"
    assert markets[0].reviewed is False


def test_discover_polymarket_markets_from_event_slug() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/events"
        assert request.url.params["slug"] == "la-mayor-2026"
        return httpx.Response(
            200,
            json=[
                {
                    "id": "event-1",
                    "slug": "la-mayor-2026",
                    "title": "LA mayoral election",
                    "markets": [
                        {
                            "id": "market-1",
                            "slug": "karen-bass-la-mayor",
                            "question": "Will Karen Bass win the LA mayoral election?",
                            "conditionId": "condition-1",
                            "outcomes": json.dumps(["Yes", "No"]),
                            "clobTokenIds": json.dumps(["yes-token", "no-token"]),
                        },
                        {
                            "id": "market-2",
                            "slug": "la-mayor-winner",
                            "question": "Who will win the LA mayoral election?",
                            "conditionId": "condition-2",
                            "outcomes": json.dumps(["Karen Bass", "Nithya Raman"]),
                            "clobTokenIds": json.dumps(["bass-token", "raman-token"]),
                        },
                    ],
                }
            ],
        )

    settings = RuntimeSettings(polymarket_gamma_api_base_url="https://gamma.test")

    markets = discover_polymarket_markets(
        _client_for(handler),
        settings=settings,
        query="los angeles mayor",
        event_slug="la-mayor-2026",
        limit=100,
        max_pages=1,
        discovered_at_utc=DISCOVERED_AT,
    )

    assert [market.candidate for market in markets] == [
        "Karen Bass",
        "Karen Bass",
        "Nithya Raman",
    ]
    assert markets[0].token_id == "yes-token"
    assert markets[0].outcome_name == "Yes"
    assert markets[1].token_id == "bass-token"
    assert markets[1].event_slug == "la-mayor-2026"
    assert all(market.reviewed is False for market in markets)


def test_merge_discovered_markets_preserves_reviewed_entries() -> None:
    existing = ProjectConfig(
        kalshi={
            "markets": [
                {
                    "candidate": "Karen Bass",
                    "ticker": "KXMAYORLA-26-BASS",
                    "reviewed": True,
                    "market_title": "Reviewed title",
                }
            ]
        }
    )

    merged = merge_discovered_markets(
        existing,
        kalshi_markets=[
            KalshiMarketConfig(
                candidate="Karen Bass",
                ticker="KXMAYORLA-26-BASS",
                market_title="Discovered title",
            )
        ],
        polymarket_markets=[
            PolymarketMarketConfig(
                candidate="Karen Bass",
                token_id="token-1",
                event_slug="la-mayor-2026",
            )
        ],
    )

    assert merged.kalshi.markets[0].market_title == "Reviewed title"
    assert merged.polymarket.event_slug == "la-mayor-2026"
    assert merged.candidates[0].name == "Karen Bass"


def test_discover_project_markets_merges_both_platforms() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "kalshi.test":
            return httpx.Response(
                200,
                json={
                    "markets": [
                        {
                            "ticker": "KXMAYORLA-26-BASS",
                            "event_ticker": "KXMAYORLA-26",
                            "title": "Will Karen Bass win the LA mayoral election?",
                            "yes_sub_title": "Karen Bass",
                            "status": "active",
                        }
                    ],
                    "cursor": "",
                },
            )
        return httpx.Response(
            200,
            json=[
                {
                    "id": "event-1",
                    "slug": "la-mayor-2026",
                    "title": "Los Angeles mayoral election",
                    "markets": [
                        {
                            "id": "market-1",
                            "question": "Will Karen Bass win?",
                            "outcomes": json.dumps(["Yes", "No"]),
                            "clobTokenIds": json.dumps(["yes-token", "no-token"]),
                        }
                    ],
                }
            ],
        )

    result = discover_project_markets(
        config=ProjectConfig(),
        settings=RuntimeSettings(
            kalshi_api_base_url="https://kalshi.test/trade-api/v2",
            polymarket_gamma_api_base_url="https://gamma.test",
        ),
        query="los angeles mayor",
        client=_client_for(handler),
        discovered_at_utc=DISCOVERED_AT,
    )

    assert result.kalshi_matches == 1
    assert result.polymarket_matches == 1
    assert result.config.kalshi.event_ticker == "KXMAYORLA-26"
    assert result.config.polymarket.event_slug == "la-mayor-2026"
