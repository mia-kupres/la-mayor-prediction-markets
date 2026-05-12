"""Event-study analysis command scaffold."""

from __future__ import annotations

from pathlib import Path
import sys


PRICE_SNAPSHOTS_PATH = Path("data/clean/price_snapshots.parquet")
EVENTS_PATH = Path("data/clean/events.parquet")


def _usable_file(path: Path) -> bool:
    return path.exists() and path.stat().st_size > 0


def main() -> int:
    missing = [
        str(path)
        for path in (PRICE_SNAPSHOTS_PATH, EVENTS_PATH)
        if not _usable_file(path)
    ]
    if missing:
        print(
            "Event-study analysis needs generated clean data first. Missing or empty: "
            + ", ".join(missing),
            file=sys.stderr,
        )
        return 0

    print(
        "Event-study analysis is not implemented yet. Phase 7 will build event_windows.parquet.",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
