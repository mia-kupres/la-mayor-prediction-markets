"""Presentation figure for the May 6, 2026 mayoral debate deep dive."""

from __future__ import annotations

import argparse
import os
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib")

import matplotlib

matplotlib.use("Agg")

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.ticker import FuncFormatter

from src.analysis.event_study import EVENTS_PATH, EVENT_WINDOWS_PATH
from src.analysis.lead_lag import (DEFAULT_FORWARD_FILL_TOLERANCE,
                                   LEAD_LAG_SUMMARY_PATH,
                                   PRICE_SNAPSHOTS_PATH,
                                   align_platform_prices)
from src.common.logging import configure_logging, get_logger
from src.transform.common import read_clean_table

LOGGER = get_logger(__name__)

DEFAULT_EVENT_ID = "nbc4_telemundo_debate_2026_05_06"
DEFAULT_CANDIDATES = ("Karen Bass", "Nithya Raman", "Spencer Pratt")
DEFAULT_OUTPUT_PATH = Path("notebooks/figures/may_6_debate_deep_dive.png")
LOCAL_TIMEZONE = ZoneInfo("America/Los_Angeles")

PLATFORM_STYLES = {
    "kalshi": {"label": "Kalshi", "color": "#1764ab", "linestyle": "-"},
    "polymarket": {"label": "Polymarket", "color": "#d95f02", "linestyle": "--"},
}
CANDIDATE_COLORS = {
    "Karen Bass": "#1b9e77",
    "Nithya Raman": "#7570b3",
    "Spencer Pratt": "#e7298a",
}


@dataclass(frozen=True)
class DebateDeepDiveData:
    """All data needed for the May 6 debate figure."""

    event_id: str
    event_name: str
    event_start_utc: pd.Timestamp
    event_end_utc: pd.Timestamp
    candidates: tuple[str, ...]
    aligned_window: pd.DataFrame
    event_windows: pd.DataFrame
    lead_lag_summary: pd.DataFrame


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Export the May 6 debate narrative chart."
    )
    parser.add_argument("--price-path", default=str(PRICE_SNAPSHOTS_PATH))
    parser.add_argument("--events-path", default=str(EVENTS_PATH))
    parser.add_argument("--event-windows-path", default=str(EVENT_WINDOWS_PATH))
    parser.add_argument("--lead-lag-summary-path", default=str(LEAD_LAG_SUMMARY_PATH))
    parser.add_argument("--output-path", default=str(DEFAULT_OUTPUT_PATH))
    parser.add_argument("--event-id", default=DEFAULT_EVENT_ID)
    parser.add_argument(
        "--candidate",
        action="append",
        dest="candidates",
        help="Candidate to include. Repeat to include multiple candidates.",
    )
    parser.add_argument("--pre-hours", type=float, default=24)
    parser.add_argument("--post-hours", type=float, default=72)
    parser.add_argument(
        "--forward-fill-minutes",
        type=float,
        default=DEFAULT_FORWARD_FILL_TOLERANCE / pd.Timedelta(minutes=1),
    )
    return parser


def load_debate_deep_dive_data(
    *,
    price_path: Path | str = PRICE_SNAPSHOTS_PATH,
    events_path: Path | str = EVENTS_PATH,
    event_windows_path: Path | str = EVENT_WINDOWS_PATH,
    lead_lag_summary_path: Path | str = LEAD_LAG_SUMMARY_PATH,
    event_id: str = DEFAULT_EVENT_ID,
    candidates: tuple[str, ...] | list[str] = DEFAULT_CANDIDATES,
    pre_window: pd.Timedelta = pd.Timedelta(hours=24),
    post_window: pd.Timedelta = pd.Timedelta(hours=72),
    forward_fill_tolerance: pd.Timedelta = DEFAULT_FORWARD_FILL_TOLERANCE,
) -> DebateDeepDiveData:
    """Load and filter clean artifacts for the debate deep-dive figure."""

    candidate_tuple = tuple(candidates)
    event = _select_event(read_clean_table(Path(events_path), "events"), event_id)
    event_start = pd.Timestamp(event["event_time_utc"]).tz_convert("UTC")
    event_end = event_start + pd.Timedelta(hours=1)

    prices = read_clean_table(Path(price_path), "price_snapshots")
    aligned = align_platform_prices(
        prices,
        candidates=candidate_tuple,
        tolerance=forward_fill_tolerance,
    )
    aligned["timestamp_utc"] = pd.to_datetime(
        aligned["timestamp_utc"],
        utc=True,
        errors="coerce",
    )
    start = event_start - pre_window
    end = event_start + post_window
    aligned_window = aligned[
        (aligned["timestamp_utc"] >= start)
        & (aligned["timestamp_utc"] <= end)
    ].reset_index(drop=True)

    event_windows = read_clean_table(Path(event_windows_path), "event_windows")
    if not event_windows.empty:
        event_windows = event_windows[
            (event_windows["event_id"] == event_id)
            & event_windows["candidate"].isin(candidate_tuple)
        ].reset_index(drop=True)

    lead_lag = read_clean_table(Path(lead_lag_summary_path), "lead_lag_summary")
    if not lead_lag.empty:
        lead_lag = lead_lag[lead_lag["candidate"].isin(candidate_tuple)].reset_index(
            drop=True
        )

    return DebateDeepDiveData(
        event_id=event_id,
        event_name=str(event["event_name"]),
        event_start_utc=event_start,
        event_end_utc=event_end,
        candidates=candidate_tuple,
        aligned_window=aligned_window,
        event_windows=event_windows,
        lead_lag_summary=lead_lag,
    )


def export_debate_deep_dive_figure(
    data: DebateDeepDiveData,
    output_path: Path | str = DEFAULT_OUTPUT_PATH,
) -> Path:
    """Render and save the May 6 debate narrative chart."""

    if data.aligned_window.empty:
        raise ValueError("No aligned price data are available for the debate window")

    figure_path = Path(output_path)
    figure_path.parent.mkdir(parents=True, exist_ok=True)

    fig, axes = plt.subplots(
        nrows=4,
        ncols=1,
        figsize=(13, 11),
        sharex=True,
        gridspec_kw={"height_ratios": [1, 1, 1, 0.85], "hspace": 0.14},
    )
    event_start_local = _to_local_timestamp(data.event_start_utc)
    event_end_local = _to_local_timestamp(data.event_end_utc)
    plus_24_local = _to_local_timestamp(data.event_start_utc + pd.Timedelta(hours=24))

    for axis, candidate in zip(axes[:3], data.candidates, strict=True):
        _plot_candidate_prices(axis, data, candidate)
        _decorate_time_axis(axis, event_start_local, event_end_local, plus_24_local)
        axis.set_ylabel("Probability")
        axis.yaxis.set_major_formatter(FuncFormatter(lambda value, _pos: f"{value:.0%}"))
        axis.grid(True, alpha=0.22)
        axis.set_title(candidate, loc="left", fontsize=11, fontweight="bold")
        axis.text(
            0.012,
            0.05,
            _candidate_annotation(data, candidate),
            transform=axis.transAxes,
            fontsize=8.5,
            va="bottom",
            ha="left",
            bbox={"facecolor": "white", "alpha": 0.78, "edgecolor": "#dddddd"},
        )

    _plot_gap_panel(axes[3], data)
    _decorate_time_axis(axes[3], event_start_local, event_end_local, plus_24_local)
    axes[3].axhline(0, color="#333333", linewidth=0.8)
    axes[3].set_ylabel("Kalshi - Polymarket\n(pp)")
    axes[3].yaxis.set_major_formatter(
        FuncFormatter(lambda value, _pos: f"{value * 100:.0f}")
    )
    axes[3].grid(True, alpha=0.22)
    axes[3].legend(loc="upper left", ncol=3, fontsize=8, frameon=True)

    axes[0].legend(loc="upper left", ncol=3, fontsize=8, frameon=True)
    axes[-1].xaxis.set_major_formatter(
        mdates.DateFormatter("%b %d\n%I %p", tz=LOCAL_TIMEZONE)
    )
    axes[-1].set_xlabel("Los Angeles time")

    fig.suptitle(
        "May 6 LA Mayor Debate: Bass and Pratt Up, Raman Down",
        fontsize=15,
        fontweight="bold",
        y=0.985,
    )
    fig.text(
        0.5,
        0.955,
        "Debate window shaded: Wednesday May 6, 2026, 5:00-6:00 PM PDT. "
        "Prices are aligned with a 15-minute forward-fill tolerance.",
        ha="center",
        fontsize=9,
    )
    fig.savefig(figure_path, dpi=180, bbox_inches="tight")
    plt.close(fig)
    return figure_path


def _plot_candidate_prices(
    axis: plt.Axes,
    data: DebateDeepDiveData,
    candidate: str,
) -> None:
    candidate_frame = data.aligned_window[
        data.aligned_window["candidate"] == candidate
    ].copy()
    candidate_frame["timestamp_local"] = _to_local_series(
        candidate_frame["timestamp_utc"]
    )
    for platform, style in PLATFORM_STYLES.items():
        axis.plot(
            candidate_frame["timestamp_local"],
            candidate_frame[f"{platform}_price"],
            label=style["label"],
            color=style["color"],
            linestyle=style["linestyle"],
            linewidth=1.7,
        )


def _plot_gap_panel(axis: plt.Axes, data: DebateDeepDiveData) -> None:
    for candidate in data.candidates:
        candidate_frame = data.aligned_window[
            data.aligned_window["candidate"] == candidate
        ].dropna(subset=["price_gap"])
        if candidate_frame.empty:
            continue
        axis.plot(
            _to_local_series(candidate_frame["timestamp_utc"]),
            candidate_frame["price_gap"],
            color=CANDIDATE_COLORS.get(candidate, "#444444"),
            linewidth=1.35,
            label=candidate,
        )


def _decorate_time_axis(
    axis: plt.Axes,
    event_start_local: pd.Timestamp,
    event_end_local: pd.Timestamp,
    plus_24_local: pd.Timestamp,
) -> None:
    axis.axvspan(
        event_start_local,
        event_end_local,
        color="#f2c14e",
        alpha=0.28,
        label="Debate hour",
    )
    axis.axvline(
        plus_24_local,
        color="#555555",
        linestyle=":",
        linewidth=1.0,
        label="+24h",
    )


def _candidate_annotation(data: DebateDeepDiveData, candidate: str) -> str:
    rows = data.event_windows[data.event_windows["candidate"] == candidate]
    lines = []
    for platform in ("kalshi", "polymarket"):
        platform_row = rows[rows["platform"] == platform]
        if platform_row.empty:
            continue
        row = platform_row.iloc[0]
        label = PLATFORM_STYLES[platform]["label"]
        lines.append(
            f"{label}: 24h {_pp(row['price_change_24h'])}, "
            f"72h {_pp(row['price_change_72h'])}"
        )
    lead_row = data.lead_lag_summary[data.lead_lag_summary["candidate"] == candidate]
    if not lead_row.empty:
        row = lead_row.iloc[0]
        conclusion = str(row["conclusion"])
        lag = row["best_lag_minutes"]
        if pd.notna(lag):
            lines.append(f"Lead-lag: {conclusion}, best lag {int(lag)}m")
        else:
            lines.append(f"Lead-lag: {conclusion}")
    return "\n".join(lines)


def _select_event(events: pd.DataFrame, event_id: str) -> pd.Series:
    matches = events[events["event_id"] == event_id]
    if matches.empty:
        raise ValueError(f"Event not found: {event_id}")
    event = matches.iloc[0].copy()
    event["event_time_utc"] = pd.Timestamp(event["event_time_utc"])
    if event["event_time_utc"].tzinfo is None:
        event["event_time_utc"] = event["event_time_utc"].tz_localize("UTC")
    return event


def _to_local_series(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series, utc=True, errors="coerce").dt.tz_convert(
        LOCAL_TIMEZONE
    )


def _to_local_timestamp(timestamp: pd.Timestamp) -> pd.Timestamp:
    return pd.Timestamp(timestamp).tz_convert(LOCAL_TIMEZONE)


def _pp(value: object) -> str:
    if pd.isna(value):
        return "n/a"
    return f"{float(value) * 100:+.1f} pp"


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    args = build_parser().parse_args(argv)
    data = load_debate_deep_dive_data(
        price_path=Path(args.price_path),
        events_path=Path(args.events_path),
        event_windows_path=Path(args.event_windows_path),
        lead_lag_summary_path=Path(args.lead_lag_summary_path),
        event_id=args.event_id,
        candidates=tuple(args.candidates or DEFAULT_CANDIDATES),
        pre_window=pd.Timedelta(hours=args.pre_hours),
        post_window=pd.Timedelta(hours=args.post_hours),
        forward_fill_tolerance=pd.Timedelta(minutes=args.forward_fill_minutes),
    )
    output_path = export_debate_deep_dive_figure(data, Path(args.output_path))
    LOGGER.info("Wrote May 6 debate deep-dive figure to %s", output_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
