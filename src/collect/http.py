"""HTTP helpers shared by API collectors."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx

RETRY_STATUS_CODES = {429, 500, 502, 503, 504}


@dataclass(frozen=True)
class JsonResponse:
    url: str
    status_code: int
    payload: Any


def request_json(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    retries: int = 2,
    backoff_seconds: float = 0.5,
    **kwargs: Any,
) -> JsonResponse:
    """Request JSON with simple retry handling for throttling and transient errors."""

    attempt = 0
    while True:
        response = client.request(method, url, **kwargs)
        if response.status_code not in RETRY_STATUS_CODES or attempt >= retries:
            response.raise_for_status()
            return JsonResponse(
                url=str(response.url),
                status_code=response.status_code,
                payload=response.json(),
            )

        sleep_seconds = _retry_sleep_seconds(response, backoff_seconds, attempt)
        if sleep_seconds > 0:
            time.sleep(sleep_seconds)
        attempt += 1


def _retry_sleep_seconds(
    response: httpx.Response,
    backoff_seconds: float,
    attempt: int,
) -> float:
    retry_after = response.headers.get("retry-after")
    if retry_after:
        try:
            return max(float(retry_after), 0.0)
        except ValueError:
            pass
    return max(backoff_seconds, 0.0) * (2**attempt)
