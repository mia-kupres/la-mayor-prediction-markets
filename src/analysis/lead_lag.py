"""Lead-lag analysis utilities for Kalshi and Polymarket prices."""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import statsmodels.api as sm

from src.common.io import write_parquet_atomic
from src.common.logging import configure_logging, get_logger
from src.common.schema import (LEAD_LAG_CORRELATIONS_SCHEMA,
                               LEAD_LAG_REGRESSIONS_SCHEMA,
                               LEAD_LAG_SUMMARY_SCHEMA)
from src.transform.common import frame_for_schema, read_clean_table

LOGGER = get_logger(__name__)

PRICE_SNAPSHOTS_PATH = Path("data/clean/price_snapshots.parquet")
LEAD_LAG_SUMMARY_PATH = Path("data/clean/lead_lag_summary.parquet")
LEAD_LAG_CORRELATIONS_PATH = Path("data/clean/lead_lag_correlations.parquet")
LEAD_LAG_REGRESSIONS_PATH = Path("data/clean/lead_lag_regressions.parquet")

KALSHI = "kalshi"
POLYMARKET = "polymarket"
PLATFORMS = (KALSHI, POLYMARKET)

DEFAULT_MAX_LAG_MINUTES = 15
DEFAULT_FORWARD_FILL_TOLERANCE = pd.Timedelta(minutes=DEFAULT_MAX_LAG_MINUTES)
DEFAULT_MIN_OBSERVATIONS = 20


class InsufficientObservationsError(ValueError):
    """Raised when a candidate has too little aligned data for regression."""


@dataclass(frozen=True)
class LeadLagResult:
    """Reusable analysis outputs for notebooks and command-line summaries."""

    aligned_prices: pd.DataFrame
    correlations: pd.DataFrame
    regression_results: pd.DataFrame
    summary: pd.DataFrame
    models: dict[tuple[str, str], Any]

    def model_summaries(self) -> dict[tuple[str, str], str]:
        """Return text summaries for fitted statsmodels regressions."""

        return {key: model.summary().as_text() for key, model in self.models.items()}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Compare Kalshi and Polymarket timing by candidate."
    )
    parser.add_argument("--price-path", default=str(PRICE_SNAPSHOTS_PATH))
    parser.add_argument("--summary-output-path", default=str(LEAD_LAG_SUMMARY_PATH))
    parser.add_argument(
        "--correlations-output-path",
        default=str(LEAD_LAG_CORRELATIONS_PATH),
    )
    parser.add_argument(
        "--regressions-output-path",
        default=str(LEAD_LAG_REGRESSIONS_PATH),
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
        help=(
            "Maximum age for carrying a platform price forward. The default "
            "matches the maximum lag window so coarser sampled price history "
            "can still produce returns when a new observation arrives."
        ),
    )
    parser.add_argument(
        "--max-lag-minutes",
        type=int,
        default=DEFAULT_MAX_LAG_MINUTES,
        help="Maximum positive and negative lag to evaluate.",
    )
    parser.add_argument(
        "--min-observations",
        type=int,
        default=DEFAULT_MIN_OBSERVATIONS,
        help="Minimum paired observations required for correlation/regression.",
    )
    return parser


def write_lead_lag_outputs(
    result: LeadLagResult,
    *,
    summary_output_path: Path | str = LEAD_LAG_SUMMARY_PATH,
    correlations_output_path: Path | str = LEAD_LAG_CORRELATIONS_PATH,
    regressions_output_path: Path | str = LEAD_LAG_REGRESSIONS_PATH,
) -> dict[str, Path]:
    """Persist reusable lead-lag output tables."""

    summary = _lead_lag_frame_for_schema(result.summary, "lead_lag_summary")
    correlations = _lead_lag_frame_for_schema(
        result.correlations,
        "lead_lag_correlations",
    )
    regressions = _lead_lag_frame_for_schema(
        result.regression_results,
        "lead_lag_regressions",
    )
    return {
        "summary": write_parquet_atomic(
            summary,
            Path(summary_output_path),
            schema=LEAD_LAG_SUMMARY_SCHEMA,
        ),
        "correlations": write_parquet_atomic(
            correlations,
            Path(correlations_output_path),
            schema=LEAD_LAG_CORRELATIONS_SCHEMA,
        ),
        "regressions": write_parquet_atomic(
            regressions,
            Path(regressions_output_path),
            schema=LEAD_LAG_REGRESSIONS_SCHEMA,
        ),
    }


def load_price_snapshots(path: Path | str = PRICE_SNAPSHOTS_PATH) -> pd.DataFrame:
    """Load clean price snapshots with analysis-ready dtypes."""

    return _prepare_price_snapshots(read_clean_table(Path(path), "price_snapshots"))


def run_lead_lag_analysis(
    *,
    price_path: Path | str = PRICE_SNAPSHOTS_PATH,
    candidates: list[str] | tuple[str, ...] | set[str] | str | None = None,
    forward_fill_tolerance: pd.Timedelta = DEFAULT_FORWARD_FILL_TOLERANCE,
    max_lag_minutes: int = DEFAULT_MAX_LAG_MINUTES,
    min_observations: int = DEFAULT_MIN_OBSERVATIONS,
) -> LeadLagResult:
    """Load clean prices and run the full lead-lag workflow."""

    price_snapshots = load_price_snapshots(price_path)
    aligned = align_platform_prices(
        price_snapshots,
        candidates=candidates,
        tolerance=forward_fill_tolerance,
    )
    lag_range = range(-max_lag_minutes, max_lag_minutes + 1)
    correlations = compute_cross_correlations(
        aligned,
        lags=lag_range,
        min_observations=min_observations,
    )
    regression_results, models = run_lagged_regressions(
        aligned,
        max_lag_minutes=max_lag_minutes,
        min_observations=min_observations,
        raise_on_insufficient=False,
    )
    summary = summarize_lead_lag(correlations, regression_results)
    return LeadLagResult(
        aligned_prices=aligned,
        correlations=correlations,
        regression_results=regression_results,
        summary=summary,
        models=models,
    )


def align_platform_prices(
    price_snapshots: pd.DataFrame,
    *,
    candidates: list[str] | tuple[str, ...] | set[str] | str | None = None,
    freq: str = "1min",
    tolerance: pd.Timedelta = DEFAULT_FORWARD_FILL_TOLERANCE,
) -> pd.DataFrame:
    """Align Kalshi and Polymarket prices by candidate and minute.

    Prices are carried forward only while the source minute is within
    ``tolerance``. The gap is always Kalshi minus Polymarket.
    """

    frame = _prepare_price_snapshots(price_snapshots)
    frame = _filter_candidates(frame, candidates)
    if frame.empty:
        return _empty_aligned_frame()

    frame["minute_utc"] = frame["timestamp_utc"].dt.floor(freq)
    frame = frame.sort_values(["candidate", "platform", "timestamp_utc"])
    minute_prices = (
        frame.groupby(["candidate", "platform", "minute_utc"], as_index=False)
        .agg(price=("_price_value", "last"), observed_at=("timestamp_utc", "last"))
        .sort_values(["candidate", "platform", "minute_utc"])
    )

    rows: list[pd.DataFrame] = []
    for candidate, candidate_prices in minute_prices.groupby("candidate", sort=True):
        if not set(PLATFORMS).issubset(set(candidate_prices["platform"])):
            LOGGER.info("Skipping %s because both platforms are not present", candidate)
            continue

        start = candidate_prices["minute_utc"].min()
        end = candidate_prices["minute_utc"].max()
        minute_index = pd.date_range(start=start, end=end, freq=freq)
        candidate_row = pd.DataFrame(
            {
                "candidate": candidate,
                "timestamp_utc": minute_index,
            }
        )

        for platform in PLATFORMS:
            platform_prices = candidate_prices[
                candidate_prices["platform"] == platform
            ].set_index("minute_utc")
            platform_aligned = _bounded_forward_fill(
                platform_prices,
                minute_index,
                tolerance=tolerance,
            )
            candidate_row[f"{platform}_price"] = platform_aligned["price"].to_numpy()
            candidate_row[f"{platform}_observed_at"] = platform_aligned[
                "observed_at"
            ].to_numpy()
            candidate_row[f"{platform}_age_seconds"] = platform_aligned[
                "age_seconds"
            ].to_numpy()

        candidate_row["price_gap"] = (
            candidate_row["kalshi_price"] - candidate_row["polymarket_price"]
        )
        rows.append(candidate_row)

    if not rows:
        return _empty_aligned_frame()
    return pd.concat(rows, ignore_index=True)[_aligned_columns()]


def compute_cross_correlations(
    aligned_prices: pd.DataFrame,
    *,
    lags: range | list[int] | tuple[int, ...] = range(
        -DEFAULT_MAX_LAG_MINUTES,
        DEFAULT_MAX_LAG_MINUTES + 1,
    ),
    min_observations: int = DEFAULT_MIN_OBSERVATIONS,
    candidates: list[str] | tuple[str, ...] | set[str] | str | None = None,
) -> pd.DataFrame:
    """Calculate return correlations across signed lag windows.

    Positive lag values indicate Kalshi leads Polymarket by that many minutes.
    Negative values indicate Polymarket leads Kalshi.
    """

    lagged = build_lagged_returns(
        aligned_prices,
        max_lag_minutes=max(abs(int(lag)) for lag in lags) if lags else 0,
        candidates=candidates,
    )
    rows: list[dict[str, Any]] = []
    for candidate, candidate_frame in lagged.groupby("candidate", sort=True):
        candidate_frame = candidate_frame.sort_values("timestamp_utc")
        for lag in lags:
            lag = int(lag)
            comparison = pd.DataFrame(
                {
                    "kalshi_return": candidate_frame["kalshi_return"],
                    "polymarket_return": candidate_frame["polymarket_return"].shift(
                        -lag
                    ),
                }
            ).dropna()
            observations = len(comparison)
            correlation = None
            if observations >= min_observations and _has_variation(comparison):
                correlation = float(
                    comparison["kalshi_return"].corr(
                        comparison["polymarket_return"]
                    )
                )
            rows.append(
                {
                    "candidate": candidate,
                    "lag_minutes": lag,
                    "lead_platform": _lead_platform_for_lag(lag),
                    "correlation": correlation,
                    "observations": observations,
                }
            )
    return pd.DataFrame(
        rows,
        columns=[
            "candidate",
            "lag_minutes",
            "lead_platform",
            "correlation",
            "observations",
        ],
    )


def build_lagged_returns(
    aligned_prices: pd.DataFrame,
    *,
    max_lag_minutes: int = DEFAULT_MAX_LAG_MINUTES,
    candidates: list[str] | tuple[str, ...] | set[str] | str | None = None,
) -> pd.DataFrame:
    """Build per-candidate price returns and lagged return predictors."""

    if max_lag_minutes < 0:
        raise ValueError("max_lag_minutes must be non-negative")

    frame = _prepare_aligned_prices(aligned_prices)
    frame = _filter_candidates(frame, candidates)
    if frame.empty:
        return frame

    pieces: list[pd.DataFrame] = []
    for _, candidate_frame in frame.groupby("candidate", sort=True):
        candidate_frame = candidate_frame.sort_values("timestamp_utc").copy()
        candidate_frame["kalshi_return"] = candidate_frame["kalshi_price"].diff()
        candidate_frame["polymarket_return"] = candidate_frame[
            "polymarket_price"
        ].diff()
        for lag in range(1, max_lag_minutes + 1):
            candidate_frame[f"kalshi_return_lag_{lag}"] = candidate_frame[
                "kalshi_return"
            ].shift(lag)
            candidate_frame[f"polymarket_return_lag_{lag}"] = candidate_frame[
                "polymarket_return"
            ].shift(lag)
        pieces.append(candidate_frame)

    return pd.concat(pieces, ignore_index=True)


def fit_lagged_regression(
    lagged_returns: pd.DataFrame,
    *,
    candidate: str,
    direction: str,
    max_lag_minutes: int = DEFAULT_MAX_LAG_MINUTES,
    min_observations: int = DEFAULT_MIN_OBSERVATIONS,
) -> Any:
    """Fit one directional lagged regression for a single candidate.

    ``direction="kalshi_leads"`` predicts current Polymarket returns from prior
    Kalshi returns. ``direction="polymarket_leads"`` does the reverse.
    """

    dependent, predictors = _regression_columns(direction, max_lag_minutes)
    frame = lagged_returns[lagged_returns["candidate"] == candidate]
    model_frame = frame[[dependent, *predictors]].dropna()
    required = max(min_observations, len(predictors) + 2)
    if len(model_frame) < required:
        raise InsufficientObservationsError(
            f"{candidate} has {len(model_frame)} usable observations for "
            f"{direction}; at least {required} are required"
        )
    if not _has_variation(model_frame[[dependent, *predictors]]):
        raise InsufficientObservationsError(
            f"{candidate} has insufficient return variation for {direction}"
        )

    y = model_frame[dependent]
    x = sm.add_constant(model_frame[predictors], has_constant="add")
    return sm.OLS(y, x).fit()


def run_lagged_regressions(
    aligned_prices: pd.DataFrame,
    *,
    max_lag_minutes: int = DEFAULT_MAX_LAG_MINUTES,
    min_observations: int = DEFAULT_MIN_OBSERVATIONS,
    candidates: list[str] | tuple[str, ...] | set[str] | str | None = None,
    raise_on_insufficient: bool = False,
) -> tuple[pd.DataFrame, dict[tuple[str, str], Any]]:
    """Run directional lagged regressions and return tidy coefficients."""

    lagged = build_lagged_returns(
        aligned_prices,
        max_lag_minutes=max_lag_minutes,
        candidates=candidates,
    )
    rows: list[dict[str, Any]] = []
    models: dict[tuple[str, str], Any] = {}
    if lagged.empty:
        return _empty_regression_results(), models

    for candidate in sorted(lagged["candidate"].dropna().unique()):
        for direction in ("kalshi_leads", "polymarket_leads"):
            try:
                model = fit_lagged_regression(
                    lagged,
                    candidate=candidate,
                    direction=direction,
                    max_lag_minutes=max_lag_minutes,
                    min_observations=min_observations,
                )
            except InsufficientObservationsError as error:
                if raise_on_insufficient:
                    raise
                rows.append(_insufficient_regression_row(candidate, direction, error))
                continue

            models[(candidate, direction)] = model
            dependent, _ = _regression_columns(direction, max_lag_minutes)
            for predictor in model.params.index:
                lag_minutes = _lag_from_predictor(predictor)
                rows.append(
                    {
                        "candidate": candidate,
                        "direction": direction,
                        "dependent_variable": dependent,
                        "predictor": predictor,
                        "lag_minutes": lag_minutes,
                        "coefficient": float(model.params[predictor]),
                        "std_error": float(model.bse[predictor]),
                        "t_stat": float(model.tvalues[predictor]),
                        "p_value": float(model.pvalues[predictor]),
                        "observations": int(model.nobs),
                        "r_squared": float(model.rsquared),
                        "adj_r_squared": float(model.rsquared_adj),
                        "status": "ok",
                        "error": None,
                    }
                )

    return pd.DataFrame(rows, columns=_regression_columns_output()), models


def summarize_lead_lag(
    correlations: pd.DataFrame,
    regression_results: pd.DataFrame,
    *,
    min_abs_correlation: float = 0.1,
    alpha: float = 0.05,
) -> pd.DataFrame:
    """Classify lead-lag evidence for each candidate."""

    candidates = sorted(
        set(correlations.get("candidate", pd.Series(dtype=str)).dropna())
        | set(regression_results.get("candidate", pd.Series(dtype=str)).dropna())
    )
    rows: list[dict[str, Any]] = []
    for candidate in candidates:
        best_correlation = _best_correlation_row(correlations, candidate)
        correlation_direction = _direction_from_correlation(
            best_correlation,
            min_abs_correlation=min_abs_correlation,
        )
        regression_direction, regression_p_value = _direction_from_regressions(
            regression_results,
            candidate,
            alpha=alpha,
        )
        conclusion = _combine_evidence(correlation_direction, regression_direction)
        rows.append(
            {
                "candidate": candidate,
                "conclusion": conclusion,
                "best_lag_minutes": _row_value(best_correlation, "lag_minutes"),
                "best_correlation": _row_value(best_correlation, "correlation"),
                "correlation_observations": _row_value(
                    best_correlation,
                    "observations",
                ),
                "regression_direction": regression_direction,
                "regression_p_value": regression_p_value,
                "evidence": _evidence_text(
                    correlation_direction,
                    regression_direction,
                    conclusion,
                ),
            }
        )
    return pd.DataFrame(
        rows,
        columns=[
            "candidate",
            "conclusion",
            "best_lag_minutes",
            "best_correlation",
            "correlation_observations",
            "regression_direction",
            "regression_p_value",
            "evidence",
        ],
    )


def _prepare_price_snapshots(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame_for_schema(frame.to_dict("records"), "price_snapshots")
    if frame.empty:
        return frame.assign(_price_value=pd.Series(dtype="float64"))

    frame = frame.copy()
    frame["timestamp_utc"] = pd.to_datetime(
        frame["timestamp_utc"], utc=True, errors="coerce"
    )
    frame["platform"] = frame["platform"].astype("string").str.lower()
    for column in ("midpoint", "last_trade_price"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame["_price_value"] = frame["midpoint"].combine_first(frame["last_trade_price"])
    frame = frame[
        frame["platform"].isin(PLATFORMS)
        & frame["timestamp_utc"].notna()
        & frame["candidate"].notna()
        & frame["_price_value"].notna()
    ]
    return frame.reset_index(drop=True)


def _lead_lag_frame_for_schema(frame: pd.DataFrame, table_name: str) -> pd.DataFrame:
    prepared = frame_for_schema(frame.to_dict("records"), table_name)
    integer_columns = {
        "lead_lag_summary": ["best_lag_minutes", "correlation_observations"],
        "lead_lag_correlations": ["lag_minutes", "observations"],
        "lead_lag_regressions": ["lag_minutes", "observations"],
    }[table_name]
    for column in integer_columns:
        prepared[column] = pd.to_numeric(prepared[column], errors="coerce").astype(
            "Int64"
        )
    return prepared


def _prepare_aligned_prices(frame: pd.DataFrame) -> pd.DataFrame:
    columns = _aligned_columns()
    if frame.empty:
        return _empty_aligned_frame()

    prepared = frame.copy()
    for column in columns:
        if column not in prepared.columns:
            prepared[column] = None
    prepared = prepared[columns]
    prepared["timestamp_utc"] = pd.to_datetime(
        prepared["timestamp_utc"], utc=True, errors="coerce"
    )
    for column in ("kalshi_price", "polymarket_price", "price_gap"):
        prepared[column] = pd.to_numeric(prepared[column], errors="coerce")
    prepared = prepared.dropna(subset=["candidate", "timestamp_utc"])
    return prepared.sort_values(["candidate", "timestamp_utc"]).reset_index(drop=True)


def _bounded_forward_fill(
    platform_prices: pd.DataFrame,
    minute_index: pd.DatetimeIndex,
    *,
    tolerance: pd.Timedelta,
) -> pd.DataFrame:
    source_minutes = pd.Series(platform_prices.index, index=platform_prices.index)
    aligned = pd.DataFrame(index=minute_index)
    aligned["price"] = platform_prices["price"].reindex(minute_index).ffill()
    aligned["observed_at"] = platform_prices["observed_at"].reindex(minute_index).ffill()
    aligned["source_minute"] = source_minutes.reindex(minute_index).ffill()
    aligned["age"] = aligned.index.to_series(index=minute_index) - aligned[
        "source_minute"
    ]
    valid = aligned["source_minute"].notna() & (aligned["age"] <= tolerance)
    aligned.loc[~valid, ["price", "observed_at"]] = pd.NA
    aligned["age_seconds"] = aligned["age"].dt.total_seconds().where(valid)
    return aligned[["price", "observed_at", "age_seconds"]]


def _filter_candidates(
    frame: pd.DataFrame,
    candidates: list[str] | tuple[str, ...] | set[str] | str | None,
) -> pd.DataFrame:
    if candidates is None:
        return frame
    candidate_set = {candidates} if isinstance(candidates, str) else set(candidates)
    return frame[frame["candidate"].isin(candidate_set)].reset_index(drop=True)


def _has_variation(frame: pd.DataFrame) -> bool:
    numeric = frame.apply(pd.to_numeric, errors="coerce")
    return bool((numeric.nunique(dropna=True) > 1).all())


def _regression_columns(
    direction: str,
    max_lag_minutes: int,
) -> tuple[str, list[str]]:
    if max_lag_minutes < 1:
        raise ValueError("max_lag_minutes must be at least 1 for regressions")
    if direction == "kalshi_leads":
        return (
            "polymarket_return",
            [f"kalshi_return_lag_{lag}" for lag in range(1, max_lag_minutes + 1)],
        )
    if direction == "polymarket_leads":
        return (
            "kalshi_return",
            [
                f"polymarket_return_lag_{lag}"
                for lag in range(1, max_lag_minutes + 1)
            ],
        )
    raise ValueError(
        "direction must be either 'kalshi_leads' or 'polymarket_leads'"
    )


def _lead_platform_for_lag(lag: int) -> str:
    if lag > 0:
        return KALSHI
    if lag < 0:
        return POLYMARKET
    return "synchronous"


def _lag_from_predictor(predictor: str) -> int | None:
    if predictor == "const":
        return None
    try:
        return int(predictor.rsplit("_", maxsplit=1)[-1])
    except ValueError:
        return None


def _best_correlation_row(
    correlations: pd.DataFrame,
    candidate: str,
) -> pd.Series | None:
    if correlations.empty:
        return None
    candidate_rows = correlations[
        (correlations["candidate"] == candidate) & correlations["correlation"].notna()
    ].copy()
    if candidate_rows.empty:
        return None
    candidate_rows["_abs_correlation"] = candidate_rows["correlation"].abs()
    return candidate_rows.sort_values(
        ["_abs_correlation", "observations"],
        ascending=[False, False],
    ).iloc[0]


def _direction_from_correlation(
    row: pd.Series | None,
    *,
    min_abs_correlation: float,
) -> str | None:
    if row is None:
        return None
    correlation = row["correlation"]
    lag = int(row["lag_minutes"])
    if pd.isna(correlation) or correlation < min_abs_correlation or lag == 0:
        return None
    return "kalshi_leads" if lag > 0 else "polymarket_leads"


def _direction_from_regressions(
    regression_results: pd.DataFrame,
    candidate: str,
    *,
    alpha: float,
) -> tuple[str | None, float | None]:
    if regression_results.empty:
        return None, None
    rows = regression_results[
        (regression_results["candidate"] == candidate)
        & (regression_results["status"] == "ok")
        & (regression_results["predictor"] != "const")
        & (regression_results["coefficient"] > 0)
        & regression_results["p_value"].notna()
    ]
    if rows.empty:
        return None, None

    best_by_direction = (
        rows.sort_values("p_value").groupby("direction", as_index=False).first()
    )
    significant = best_by_direction[best_by_direction["p_value"] <= alpha]
    if significant.empty:
        return None, None
    best = significant.sort_values("p_value").iloc[0]
    return str(best["direction"]), float(best["p_value"])


def _combine_evidence(
    correlation_direction: str | None,
    regression_direction: str | None,
) -> str:
    if correlation_direction is not None and regression_direction is not None:
        if correlation_direction == regression_direction:
            return correlation_direction
        return "inconclusive"
    if regression_direction is not None:
        return regression_direction
    if correlation_direction is not None:
        return correlation_direction
    return "inconclusive"


def _evidence_text(
    correlation_direction: str | None,
    regression_direction: str | None,
    conclusion: str,
) -> str:
    if conclusion == "inconclusive":
        return "No consistent directional lead-lag evidence."
    sources = []
    if correlation_direction == conclusion:
        sources.append("cross-correlation")
    if regression_direction == conclusion:
        sources.append("lagged regression")
    return f"{conclusion} based on {' and '.join(sources)}."


def _row_value(row: pd.Series | None, column: str) -> Any:
    if row is None:
        return None
    value = row[column]
    if pd.isna(value):
        return None
    if column in {"lag_minutes", "observations"}:
        return int(value)
    return float(value) if isinstance(value, float) else value


def _insufficient_regression_row(
    candidate: str,
    direction: str,
    error: Exception,
) -> dict[str, Any]:
    dependent, _ = _regression_columns(direction, 1)
    return {
        "candidate": candidate,
        "direction": direction,
        "dependent_variable": dependent,
        "predictor": None,
        "lag_minutes": None,
        "coefficient": None,
        "std_error": None,
        "t_stat": None,
        "p_value": None,
        "observations": 0,
        "r_squared": None,
        "adj_r_squared": None,
        "status": "insufficient_observations",
        "error": str(error),
    }


def _aligned_columns() -> list[str]:
    return [
        "candidate",
        "timestamp_utc",
        "kalshi_price",
        "polymarket_price",
        "kalshi_observed_at",
        "polymarket_observed_at",
        "kalshi_age_seconds",
        "polymarket_age_seconds",
        "price_gap",
    ]


def _empty_aligned_frame() -> pd.DataFrame:
    return pd.DataFrame(columns=_aligned_columns())


def _regression_columns_output() -> list[str]:
    return [
        "candidate",
        "direction",
        "dependent_variable",
        "predictor",
        "lag_minutes",
        "coefficient",
        "std_error",
        "t_stat",
        "p_value",
        "observations",
        "r_squared",
        "adj_r_squared",
        "status",
        "error",
    ]


def _empty_regression_results() -> pd.DataFrame:
    return pd.DataFrame(columns=_regression_columns_output())


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    args = build_parser().parse_args(argv)
    tolerance = pd.Timedelta(minutes=args.forward_fill_minutes)
    result = run_lead_lag_analysis(
        price_path=Path(args.price_path),
        candidates=args.candidates,
        forward_fill_tolerance=tolerance,
        max_lag_minutes=args.max_lag_minutes,
        min_observations=args.min_observations,
    )
    written = write_lead_lag_outputs(
        result,
        summary_output_path=args.summary_output_path,
        correlations_output_path=args.correlations_output_path,
        regressions_output_path=args.regressions_output_path,
    )
    LOGGER.info(
        "Wrote lead-lag outputs: summary=%s correlations=%s regressions=%s",
        written["summary"],
        written["correlations"],
        written["regressions"],
    )
    if result.aligned_prices.empty:
        print(
            "Lead-lag analysis needs overlapping Kalshi and Polymarket clean price data.",
            file=sys.stderr,
        )
        return 0
    if result.summary.empty:
        print("No lead-lag summary rows were produced.", file=sys.stderr)
        return 0

    print(result.summary.to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
