"""Raw archive helpers for API collectors."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.common.io import write_jsonl_records
from src.common.time import format_utc, utc_now


def build_raw_record(
    *,
    platform: str,
    endpoint: str,
    request: dict[str, Any],
    response: Any,
    collection_time_utc: str | None = None,
    status_code: int | None = None,
    url: str | None = None,
) -> dict[str, Any]:
    """Build the standard raw archive wrapper record."""

    record: dict[str, Any] = {
        "platform": platform,
        "endpoint": endpoint,
        "collection_time_utc": collection_time_utc or format_utc(utc_now()),
        "request": request,
        "response": response,
    }
    if status_code is not None:
        record["status_code"] = status_code
    if url is not None:
        record["url"] = url
    return record


@dataclass(frozen=True)
class RawArchiveSink:
    """Append raw wrapper records into dated JSONL.GZ archive files."""

    platform: str
    raw_dir: Path
    collection_time_utc: str

    def write(
        self,
        *,
        endpoint: str,
        request: dict[str, Any],
        response: Any,
        status_code: int | None = None,
        url: str | None = None,
    ) -> Path:
        output_path = self.path_for_endpoint(endpoint)
        record = build_raw_record(
            platform=self.platform,
            endpoint=endpoint,
            request=request,
            response=response,
            collection_time_utc=self.collection_time_utc,
            status_code=status_code,
            url=url,
        )
        write_jsonl_records(output_path, [record], append=True)
        return output_path

    def path_for_endpoint(self, endpoint: str) -> Path:
        date_part = self.collection_time_utc[:10]
        endpoint_part = re.sub(r"[^a-zA-Z0-9_]+", "_", endpoint).strip("_")
        return self.raw_dir / f"{endpoint_part}_{date_part}.jsonl.gz"
