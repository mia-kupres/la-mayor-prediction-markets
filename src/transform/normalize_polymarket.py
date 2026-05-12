"""Polymarket raw archive normalization command scaffold."""

from __future__ import annotations

from pathlib import Path
import sys


RAW_DIR = Path("data/raw/polymarket")
RAW_PATTERNS = ("*.json", "*.json.gz", "*.jsonl", "*.jsonl.gz")


def has_raw_archives(raw_dir: Path = RAW_DIR) -> bool:
    if not raw_dir.exists():
        return False

    for pattern in RAW_PATTERNS:
        if next(raw_dir.glob(pattern), None) is not None:
            return True

    return False


def main() -> int:
    if not has_raw_archives():
        print(
            "No raw Polymarket archives found under data/raw/polymarket/. Nothing to normalize.",
            file=sys.stderr,
        )
        return 0

    print(
        "Polymarket normalization is not implemented yet. Phase 5 will transform raw "
        "archives into clean Parquet tables.",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
