"""Cross-platform price-gap analysis for Kalshi and Polymarket."""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from src.analysis.lead_lag import (DEFAULT_FORWARD_FILL_TOLERANCE,
                                   PRICE_SNAPSHOTS_PATH, align_platform_prices)
from src.common.io import write_parquet_atomic
from src.common.logging import configure_logging, get_logger
from src.common.schema import (PLATFORM_GAP_SUMMARY_SCHEMA,
                               PLATFORM_GAP_TIMESERIES_SCHEMA)
from src.transform.common import frame_for_schema, read_clean_table

LOGGER = get_logger(__name__)

PLATFORM_GAP_SUMMARY_PATH = Path("data/clean/platform_gap_summary.parquet")
PLATFORM_GAP_TIMESERIES_PATH = Path("data/clean/platform_gap_timeseries.parquet")


@dataclass(frozen=True)
class PlatformGapResult:
    """Reusable platform-gap output tables."""

    summary: pd.DataFrame
    timeseries: pd.DataFrame


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Summarize Kalshi minus Polymarket price gaps by candidate."
    )
    parser.add_argument("--price-path", default=str(PRICE_SNAPSHOTS_PATH))
    parser.add_argument("--summary-output-path", default=str(PLATFORM_GAP_SUMMARY_PATH))
    parser.add_argument(
        "--timeseries-output-path",
        default=str(PLATFORM_GAP_TIMESERIES_PATH),
    )
    parser.add_argument(
        "--candidate",
        action="append",
        dest="candidates",
        help="Candidate to include. Repeat to analyze multiple candidates.",
    )
    parser.add_argument(
        "--forward-fill-minutes",
        type=float,
        default=DEFAULT_FORWARD_FILL_TOLERANCE / pd.Timedelta(minutes=1),
        help="Maximum age for carrying a platform price forward.",
    )
    return parser


def run_platform_gap_analysis(
    *,
    price_path: Path | str = PRICE_SNAPSHOTS_PATH,
    candidates: list[str] | tuple[str, ...] | set[str] | str | None = None,
    forward_fill_tolerance: pd.Timedelta = DEFAULT_FORWARD_FILL_TOLERANCE,
) -> PlatformGapResult:
    """Load clean prices and build platform-gap outputs."""

    price_snapshots = read_clean_table(Path(price_path), "price_snapshots")
    aligned = align_platform_prices(
        price_snapshots,
        candidates=candidates,
        tolerance=forward_fill_tolerance,
    )
    timeseries = build_platform_gap_timeseries(aligned)
    summary = summarize_platform_gaps(timeseries)
    return PlatformGapResult(summary=summary, timeseries=timeseries)


def build_platform_gap_timeseries(aligned_prices: pd.DataFrame) -> pd.DataFrame:
    """Build one row per aligned candidate-minute with a non-null price gap."""

    if aligned_prices.empty:
        return frame_for_schema([], "platform_gap_timeseries")

    frame = aligned_prices.copy()
    required = [
        "candidate",
        "timestamp_utc",
        "kalshi_price",
        "polymarket_price",
        "price_gap",
        "kalshi_observed_at",
        "polymarket_observed_at",
        "kalshi_age_seconds",
        "polymarket_age_seconds",
    ]
    for column in required:
        if column not in frame.columns:
            frame[column] = None
    frame = frame[required]
    frame["timestamp_utc"] = pd.to_datetime(
        frame["timestamp_utc"],
        utc=True,
        errors="coerce",
    )
    frame["kalshi_observed_at"] = pd.to_datetime(
        frame["kalshi_observed_at"],
        utc=True,
        errors="coerce",
    )
    frame["polymarket_observed_at"] = pd.to_datetime(
        frame["polymarket_observed_at"],
        utc=True,
        errors="coerce",
    )
    for column in (
        "kalshi_price",
        "polymarket_price",
        "price_gap",
        "kalshi_age_seconds",
        "polymarket_age_seconds",
    ):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=["candidate", "timestamp_utc", "price_gap"]).copy()
    frame["abs_price_gap"] = frame["price_gap"].abs()
    frame = frame[
        [
            "candidate",
            "timestamp_utc",
            "kalshi_price",
            "polymarket_price",
            "price_gap",
            "abs_price_gap",
            "kalshi_observed_at",
            "polymarket_observed_at",
            "kalshi_age_seconds",
            "polymarket_age_seconds",
        ]
    ]
    frame = frame.sort_values(["candidate", "timestamp_utc"]).reset_index(drop=True)
    return frame_for_schema(frame.to_dict("records"), "platform_gap_timeseries")


def summarize_platform_gaps(timeseries: pd.DataFrame) -> pd.DataFrame:
    """Summarize candidate-level price gaps."""

    frame = frame_for_schema(timeseries.to_dict("records"), "platform_gap_timeseries")
    if frame.empty:
        return frame_for_schema([], "platform_gap_summary")

    frame = frame.dropna(subset=["candidate", "timestamp_utc", "price_gap"]).copy()
    for column in ("price_gap", "abs_price_gap"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    rows = []
    for candidate, group in frame.groupby("candidate", sort=True):
        group = group.sort_values("timestamp_utc")
        gap = group["price_gap"]
        rows.append(
            {
                "candidate": candidate,
                "observations": int(gap.count()),
                "first_timestamp_utc": group["timestamp_utc"].iloc[0],
                "last_timestamp_utc": group["timestamp_utc"].iloc[-1],
                "mean_gap": float(gap.mean()),
                "median_gap": float(gap.median()),
                "mean_abs_gap": float(gap.abs().mean()),
                "max_abs_gap": float(gap.abs().max()),
                "std_gap": float(gap.std()) if len(gap) > 1 else None,
                "latest_gap": float(gap.iloc[-1]),
                "latest_timestamp_utc": group["timestamp_utc"].iloc[-1],
                "kalshi_higher_share": float((gap > 0).mean()),
                "polymarket_higher_share": float((gap < 0).mean()),
            }
        )
    summary = frame_for_schema(rows, "platform_gap_summary")
    summary["observations"] = pd.to_numeric(
        summary["observations"],
        errors="coerce",
    ).astype("Int64")
    return summary


def write_platform_gap_outputs(
    result: PlatformGapResult,
    *,
    summary_output_path: Path | str = PLATFORM_GAP_SUMMARY_PATH,
    timeseries_output_path: Path | str = PLATFORM_GAP_TIMESERIES_PATH,
) -> dict[str, Path]:
    """Persist platform-gap output tables."""

    summary = _platform_gap_frame_for_schema(result.summary, "platform_gap_summary")
    timeseries = _platform_gap_frame_for_schema(
        result.timeseries,
        "platform_gap_timeseries",
    )
    return {
        "summary": write_parquet_atomic(
            summary,
            Path(summary_output_path),
            schema=PLATFORM_GAP_SUMMARY_SCHEMA,
        ),
        "timeseries": write_parquet_atomic(
            timeseries,
            Path(timeseries_output_path),
            schema=PLATFORM_GAP_TIMESERIES_SCHEMA,
        ),
    }


def _platform_gap_frame_for_schema(frame: pd.DataFrame, table_name: str) -> pd.DataFrame:
    prepared = frame_for_schema(frame.to_dict("records"), table_name)
    if table_name == "platform_gap_summary":
        prepared["observations"] = pd.to_numeric(
            prepared["observations"],
            errors="coerce",
        ).astype("Int64")
    return prepared


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    args = build_parser().parse_args(argv)
    result = run_platform_gap_analysis(
        price_path=Path(args.price_path),
        candidates=args.candidates,
        forward_fill_tolerance=pd.Timedelta(minutes=args.forward_fill_minutes),
    )
    written = write_platform_gap_outputs(
        result,
        summary_output_path=args.summary_output_path,
        timeseries_output_path=args.timeseries_output_path,
    )
    LOGGER.info(
        "Wrote platform-gap outputs: summary=%s timeseries=%s",
        written["summary"],
        written["timeseries"],
    )
    if result.summary.empty:
        print("No platform-gap summary rows were produced.", file=sys.stderr)
        return 0
    print(result.summary.to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
