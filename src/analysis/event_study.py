"""Build event-study windows from clean prices and campaign events."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import pandas as pd

from src.common.io import write_parquet_atomic
from src.common.logging import configure_logging, get_logger
from src.common.schema import EVENT_WINDOWS_SCHEMA
from src.transform.common import frame_for_schema, read_clean_table

LOGGER = get_logger(__name__)

PRICE_SNAPSHOTS_PATH = Path("data/clean/price_snapshots.parquet")
EVENTS_PATH = Path("data/clean/events.parquet")
EVENT_WINDOWS_PATH = Path("data/clean/event_windows.parquet")

DEFAULT_TOLERANCE = pd.Timedelta(minutes=30)
DEFAULT_SUMMARY_WINDOW = pd.Timedelta(hours=24)

PRICE_OFFSETS: dict[str, pd.Timedelta] = {
    "price_t_minus_24h": pd.Timedelta(hours=-24),
    "price_t_minus_6h": pd.Timedelta(hours=-6),
    "price_t_minus_1h": pd.Timedelta(hours=-1),
    "price_t0": pd.Timedelta(0),
    "price_t_plus_1h": pd.Timedelta(hours=1),
    "price_t_plus_6h": pd.Timedelta(hours=6),
    "price_t_plus_24h": pd.Timedelta(hours=24),
    "price_t_plus_72h": pd.Timedelta(hours=72),
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build event-study windows from clean price snapshots and events."
    )
    parser.add_argument("--price-path", default=str(PRICE_SNAPSHOTS_PATH))
    parser.add_argument("--events-path", default=str(EVENTS_PATH))
    parser.add_argument("--output-path", default=str(EVENT_WINDOWS_PATH))
    parser.add_argument(
        "--tolerance-minutes",
        type=float,
        default=DEFAULT_TOLERANCE / pd.Timedelta(minutes=1),
        help="Maximum distance from each event offset to use a price snapshot.",
    )
    return parser


def load_price_snapshots(path: Path | str = PRICE_SNAPSHOTS_PATH) -> pd.DataFrame:
    """Load clean price snapshots with analysis-ready dtypes."""

    return _prepare_price_snapshots(read_clean_table(Path(path), "price_snapshots"))


def load_events(path: Path | str = EVENTS_PATH) -> pd.DataFrame:
    """Load clean campaign events with UTC timestamps."""

    return _prepare_events(read_clean_table(Path(path), "events"))


def build_event_windows(
    price_snapshots: pd.DataFrame,
    events: pd.DataFrame,
    *,
    tolerance: pd.Timedelta = DEFAULT_TOLERANCE,
    pre_window: pd.Timedelta = DEFAULT_SUMMARY_WINDOW,
    post_window: pd.Timedelta = DEFAULT_SUMMARY_WINDOW,
) -> pd.DataFrame:
    """Build one event-window row per event, platform, and affected candidate."""

    price_snapshots = _prepare_price_snapshots(price_snapshots)
    events = _prepare_events(events)
    if price_snapshots.empty or events.empty:
        return frame_for_schema([], "event_windows")

    grouped_prices = {
        key: group.sort_values("timestamp_utc").reset_index(drop=True)
        for key, group in price_snapshots.groupby(["platform", "candidate"], dropna=True)
    }

    rows: list[dict[str, Any]] = []
    for _, event in events.iterrows():
        event_time = event["event_time_utc"]
        if _is_missing(event_time):
            LOGGER.warning("Skipping event %s with missing event_time_utc", event["event_id"])
            continue

        affected_candidates = _affected_candidate_set(event["affected_candidates"])
        for (platform, candidate), candidate_prices in grouped_prices.items():
            if affected_candidates is not None and candidate not in affected_candidates:
                continue
            rows.append(
                _event_window_row(
                    event=event,
                    platform=platform,
                    candidate=candidate,
                    prices=candidate_prices,
                    tolerance=tolerance,
                    pre_window=pre_window,
                    post_window=post_window,
                )
            )

    return frame_for_schema(rows, "event_windows")


def select_nearest_price(
    prices: pd.DataFrame,
    target_time: pd.Timestamp,
    *,
    tolerance: pd.Timedelta = DEFAULT_TOLERANCE,
) -> float | None:
    """Return the latest midpoint/last-trade price at or before a target.

    Exact matches win. Otherwise, the nearest prior observation within tolerance
    is used so event windows do not look ahead.
    """

    if prices.empty or _is_missing(target_time):
        return None

    target = _as_utc_timestamp(target_time)
    frame = prices.copy()
    frame["timestamp_utc"] = pd.to_datetime(
        frame["timestamp_utc"], utc=True, errors="coerce"
    )
    frame["_price_value"] = frame["midpoint"].combine_first(frame["last_trade_price"])
    frame = frame.dropna(subset=["timestamp_utc", "_price_value"])
    if frame.empty:
        return None

    lower_bound = target - tolerance
    frame = frame[
        (frame["timestamp_utc"] >= lower_bound)
        & (frame["timestamp_utc"] <= target)
    ].copy()
    if frame.empty:
        return None

    frame = frame.sort_values("timestamp_utc", ascending=False)
    return float(frame.iloc[0]["_price_value"])


def write_event_windows(
    frame: pd.DataFrame,
    output_path: Path | str = EVENT_WINDOWS_PATH,
) -> Path:
    """Write event-window rows to Parquet using the shared clean schema."""

    event_windows = frame_for_schema(frame.to_dict("records"), "event_windows")
    return write_parquet_atomic(
        event_windows,
        Path(output_path),
        schema=EVENT_WINDOWS_SCHEMA,
    )


def run_event_study(
    *,
    price_path: Path | str = PRICE_SNAPSHOTS_PATH,
    events_path: Path | str = EVENTS_PATH,
    output_path: Path | str = EVENT_WINDOWS_PATH,
    tolerance: pd.Timedelta = DEFAULT_TOLERANCE,
) -> pd.DataFrame:
    """Load clean inputs, build event windows, and write the output table."""

    price_snapshots = load_price_snapshots(price_path)
    events = load_events(events_path)
    event_windows = build_event_windows(
        price_snapshots,
        events,
        tolerance=tolerance,
    )
    write_event_windows(event_windows, output_path)
    return event_windows


def _prepare_price_snapshots(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame_for_schema(frame.to_dict("records"), "price_snapshots")
    if frame.empty:
        return frame

    frame = frame.copy()
    frame["timestamp_utc"] = pd.to_datetime(
        frame["timestamp_utc"], utc=True, errors="coerce"
    )
    for column in (
        "best_bid",
        "best_ask",
        "midpoint",
        "last_trade_price",
        "spread",
        "volume",
        "open_interest",
    ):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")

    frame = frame.dropna(subset=["timestamp_utc", "platform", "candidate"])
    return frame.reset_index(drop=True)


def _prepare_events(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame_for_schema(frame.to_dict("records"), "events")
    if frame.empty:
        return frame

    frame = frame.copy()
    frame["event_time_utc"] = pd.to_datetime(
        frame["event_time_utc"], utc=True, errors="coerce"
    )
    return frame.reset_index(drop=True)


def _event_window_row(
    *,
    event: pd.Series,
    platform: str,
    candidate: str,
    prices: pd.DataFrame,
    tolerance: pd.Timedelta,
    pre_window: pd.Timedelta,
    post_window: pd.Timedelta,
) -> dict[str, Any]:
    event_time = _as_utc_timestamp(event["event_time_utc"])
    row: dict[str, Any] = {
        "event_id": event["event_id"],
        "platform": platform,
        "candidate": candidate,
    }

    for column, offset in PRICE_OFFSETS.items():
        row[column] = select_nearest_price(
            prices,
            event_time + offset,
            tolerance=tolerance,
        )

    row.update(_summarize_price_windows(prices, event_time, pre_window, post_window))
    row["price_change_1h"] = _price_delta(row["price_t_plus_1h"], row["price_t0"])
    row["price_change_6h"] = _price_delta(row["price_t_plus_6h"], row["price_t0"])
    row["price_change_24h"] = _price_delta(row["price_t_plus_24h"], row["price_t0"])
    row["price_change_72h"] = _price_delta(row["price_t_plus_72h"], row["price_t0"])
    row["post_event_drift"] = _price_delta(
        row["price_t_plus_72h"],
        row["price_t_plus_1h"],
    )
    return row


def _summarize_price_windows(
    prices: pd.DataFrame,
    event_time: pd.Timestamp,
    pre_window: pd.Timedelta,
    post_window: pd.Timedelta,
) -> dict[str, float | None]:
    timestamps = prices["timestamp_utc"]
    before = prices[
        (timestamps >= event_time - pre_window) & (timestamps < event_time)
    ]
    after = prices[
        (timestamps >= event_time) & (timestamps <= event_time + post_window)
    ]

    return {
        "volume_before": _sum_or_none(before["volume"]),
        "volume_after": _sum_or_none(after["volume"]),
        "spread_before": _mean_or_none(before["spread"]),
        "spread_after": _mean_or_none(after["spread"]),
    }


def _affected_candidate_set(value: Any) -> set[str] | None:
    if _is_missing(value):
        return None

    if isinstance(value, str):
        candidates = [value]
    elif isinstance(value, list | tuple | set):
        candidates = list(value)
    elif hasattr(value, "tolist"):
        candidates = value.tolist()
    else:
        return None

    normalized = [
        str(candidate).strip()
        for candidate in candidates
        if not _is_missing(candidate) and str(candidate).strip()
    ]
    if not normalized or any(candidate.lower() == "all" for candidate in normalized):
        return None
    return set(normalized)


def _price_delta(value: Any, baseline: Any) -> float | None:
    if _is_missing(value) or _is_missing(baseline):
        return None
    return float(value) - float(baseline)


def _sum_or_none(series: pd.Series) -> float | None:
    value = pd.to_numeric(series, errors="coerce").sum(min_count=1)
    if _is_missing(value):
        return None
    return float(value)


def _mean_or_none(series: pd.Series) -> float | None:
    value = pd.to_numeric(series, errors="coerce").mean()
    if _is_missing(value):
        return None
    return float(value)


def _as_utc_timestamp(value: Any) -> pd.Timestamp:
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        return timestamp.tz_localize("UTC")
    return timestamp.tz_convert("UTC")


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    args = build_parser().parse_args(argv)
    output_path = Path(args.output_path)
    tolerance = pd.Timedelta(minutes=args.tolerance_minutes)
    frame = run_event_study(
        price_path=Path(args.price_path),
        events_path=Path(args.events_path),
        output_path=output_path,
        tolerance=tolerance,
    )
    LOGGER.info("Wrote %s event-window rows to %s", len(frame), output_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
