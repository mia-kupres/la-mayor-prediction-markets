"""Tests for shared collection helpers."""

from __future__ import annotations

from pathlib import Path

import httpx

from src.collect.http import request_json
from src.collect.raw import RawArchiveSink
from src.common.io import read_jsonl_records


def test_raw_archive_sink_writes_standard_wrapper(tmp_path: Path) -> None:
    sink = RawArchiveSink(
        platform="kalshi",
        raw_dir=tmp_path,
        collection_time_utc="2026-05-12T13:00:00Z",
    )

    path = sink.write(
        endpoint="market metadata",
        request={"method": "GET", "path": "/markets"},
        response={"markets": []},
        status_code=200,
        url="https://example.test/markets",
    )

    assert path == tmp_path / "market_metadata_2026-05-12.jsonl.gz"
    records = read_jsonl_records(path)
    assert records == [
        {
            "platform": "kalshi",
            "endpoint": "market metadata",
            "collection_time_utc": "2026-05-12T13:00:00Z",
            "request": {"method": "GET", "path": "/markets"},
            "response": {"markets": []},
            "status_code": 200,
            "url": "https://example.test/markets",
        }
    ]


def test_request_json_retries_transient_status() -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(500, json={"error": "temporary"})
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(transport=httpx.MockTransport(handler))

    response = request_json(
        client,
        "GET",
        "https://api.test/markets",
        retries=1,
        backoff_seconds=0,
    )

    assert response.status_code == 200
    assert response.payload == {"ok": True}
    assert calls["count"] == 2
