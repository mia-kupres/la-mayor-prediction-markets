"""Polymarket data collection command scaffold."""

from __future__ import annotations

import argparse
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Collect raw Polymarket data for the LA mayoral research project."
    )
    parser.add_argument("--start", help="Collection start date, formatted as YYYY-MM-DD.")
    parser.add_argument("--end", help="Collection end date, formatted as YYYY-MM-DD.")
    return parser


def main(argv: list[str] | None = None) -> int:
    build_parser().parse_args(argv)
    print(
        "Polymarket collection is not implemented yet. Phase 4 will archive official "
        "API responses under data/raw/polymarket/.",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
