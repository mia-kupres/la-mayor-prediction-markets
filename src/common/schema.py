"""Shared clean-table schema definitions."""

from __future__ import annotations

import pyarrow as pa

TIMESTAMP_UTC = pa.timestamp("us", tz="UTC")


MARKETS_SCHEMA = pa.schema(
    [
        pa.field("platform", pa.string()),
        pa.field("market_id", pa.string()),
        pa.field("event_id", pa.string()),
        pa.field("market_title", pa.string()),
        pa.field("market_url", pa.string()),
        pa.field("market_status", pa.string()),
        pa.field("open_time_utc", TIMESTAMP_UTC),
        pa.field("close_time_utc", TIMESTAMP_UTC),
        pa.field("resolution_rule", pa.string()),
        pa.field("raw_source_file", pa.string()),
    ]
)

CONTRACTS_SCHEMA = pa.schema(
    [
        pa.field("platform", pa.string()),
        pa.field("market_id", pa.string()),
        pa.field("contract_id", pa.string()),
        pa.field("candidate", pa.string()),
        pa.field("outcome_name", pa.string()),
        pa.field("ticker_or_token_id", pa.string()),
        pa.field("is_active", pa.bool_()),
        pa.field("raw_source_file", pa.string()),
    ]
)

PRICE_SNAPSHOTS_SCHEMA = pa.schema(
    [
        pa.field("timestamp_utc", TIMESTAMP_UTC),
        pa.field("platform", pa.string()),
        pa.field("market_id", pa.string()),
        pa.field("contract_id", pa.string()),
        pa.field("candidate", pa.string()),
        pa.field("best_bid", pa.float64()),
        pa.field("best_ask", pa.float64()),
        pa.field("midpoint", pa.float64()),
        pa.field("last_trade_price", pa.float64()),
        pa.field("spread", pa.float64()),
        pa.field("volume", pa.float64()),
        pa.field("open_interest", pa.float64()),
        pa.field("source_endpoint", pa.string()),
        pa.field("collection_time_utc", TIMESTAMP_UTC),
        pa.field("raw_source_file", pa.string()),
    ]
)

TRADES_SCHEMA = pa.schema(
    [
        pa.field("timestamp_utc", TIMESTAMP_UTC),
        pa.field("platform", pa.string()),
        pa.field("market_id", pa.string()),
        pa.field("contract_id", pa.string()),
        pa.field("candidate", pa.string()),
        pa.field("trade_price", pa.float64()),
        pa.field("trade_size", pa.float64()),
        pa.field("trade_side", pa.string()),
        pa.field("trade_id", pa.string()),
        pa.field("raw_source_file", pa.string()),
    ]
)

EVENTS_SCHEMA = pa.schema(
    [
        pa.field("event_id", pa.string()),
        pa.field("event_type", pa.string()),
        pa.field("event_name", pa.string()),
        pa.field("event_time_utc", TIMESTAMP_UTC),
        pa.field("event_time_local", pa.string()),
        pa.field("timezone", pa.string()),
        pa.field("description", pa.string()),
        pa.field("source_url", pa.string()),
        pa.field("affected_candidates", pa.list_(pa.string())),
        pa.field("importance_score", pa.int64()),
        pa.field("notes", pa.string()),
    ]
)

EVENT_WINDOWS_SCHEMA = pa.schema(
    [
        pa.field("event_id", pa.string()),
        pa.field("platform", pa.string()),
        pa.field("candidate", pa.string()),
        pa.field("price_t_minus_24h", pa.float64()),
        pa.field("price_t_minus_6h", pa.float64()),
        pa.field("price_t_minus_1h", pa.float64()),
        pa.field("price_t0", pa.float64()),
        pa.field("price_t_plus_1h", pa.float64()),
        pa.field("price_t_plus_6h", pa.float64()),
        pa.field("price_t_plus_24h", pa.float64()),
        pa.field("price_t_plus_72h", pa.float64()),
        pa.field("volume_before", pa.float64()),
        pa.field("volume_after", pa.float64()),
        pa.field("spread_before", pa.float64()),
        pa.field("spread_after", pa.float64()),
        pa.field("price_change_1h", pa.float64()),
        pa.field("price_change_6h", pa.float64()),
        pa.field("price_change_24h", pa.float64()),
        pa.field("price_change_72h", pa.float64()),
        pa.field("post_event_drift", pa.float64()),
    ]
)

LEAD_LAG_SUMMARY_SCHEMA = pa.schema(
    [
        pa.field("candidate", pa.string()),
        pa.field("conclusion", pa.string()),
        pa.field("best_lag_minutes", pa.int64()),
        pa.field("best_correlation", pa.float64()),
        pa.field("correlation_observations", pa.int64()),
        pa.field("regression_direction", pa.string()),
        pa.field("regression_p_value", pa.float64()),
        pa.field("evidence", pa.string()),
    ]
)

LEAD_LAG_CORRELATIONS_SCHEMA = pa.schema(
    [
        pa.field("candidate", pa.string()),
        pa.field("lag_minutes", pa.int64()),
        pa.field("lead_platform", pa.string()),
        pa.field("correlation", pa.float64()),
        pa.field("observations", pa.int64()),
    ]
)

LEAD_LAG_REGRESSIONS_SCHEMA = pa.schema(
    [
        pa.field("candidate", pa.string()),
        pa.field("direction", pa.string()),
        pa.field("dependent_variable", pa.string()),
        pa.field("predictor", pa.string()),
        pa.field("lag_minutes", pa.int64()),
        pa.field("coefficient", pa.float64()),
        pa.field("std_error", pa.float64()),
        pa.field("t_stat", pa.float64()),
        pa.field("p_value", pa.float64()),
        pa.field("observations", pa.int64()),
        pa.field("r_squared", pa.float64()),
        pa.field("adj_r_squared", pa.float64()),
        pa.field("status", pa.string()),
        pa.field("error", pa.string()),
    ]
)

PLATFORM_GAP_SUMMARY_SCHEMA = pa.schema(
    [
        pa.field("candidate", pa.string()),
        pa.field("observations", pa.int64()),
        pa.field("first_timestamp_utc", TIMESTAMP_UTC),
        pa.field("last_timestamp_utc", TIMESTAMP_UTC),
        pa.field("mean_gap", pa.float64()),
        pa.field("median_gap", pa.float64()),
        pa.field("mean_abs_gap", pa.float64()),
        pa.field("max_abs_gap", pa.float64()),
        pa.field("std_gap", pa.float64()),
        pa.field("latest_gap", pa.float64()),
        pa.field("latest_timestamp_utc", TIMESTAMP_UTC),
        pa.field("kalshi_higher_share", pa.float64()),
        pa.field("polymarket_higher_share", pa.float64()),
    ]
)

PLATFORM_GAP_TIMESERIES_SCHEMA = pa.schema(
    [
        pa.field("candidate", pa.string()),
        pa.field("timestamp_utc", TIMESTAMP_UTC),
        pa.field("kalshi_price", pa.float64()),
        pa.field("polymarket_price", pa.float64()),
        pa.field("price_gap", pa.float64()),
        pa.field("abs_price_gap", pa.float64()),
        pa.field("kalshi_observed_at", TIMESTAMP_UTC),
        pa.field("polymarket_observed_at", TIMESTAMP_UTC),
        pa.field("kalshi_age_seconds", pa.float64()),
        pa.field("polymarket_age_seconds", pa.float64()),
    ]
)

CLEAN_TABLE_SCHEMAS: dict[str, pa.Schema] = {
    "markets": MARKETS_SCHEMA,
    "contracts": CONTRACTS_SCHEMA,
    "price_snapshots": PRICE_SNAPSHOTS_SCHEMA,
    "trades": TRADES_SCHEMA,
    "events": EVENTS_SCHEMA,
    "event_windows": EVENT_WINDOWS_SCHEMA,
    "lead_lag_summary": LEAD_LAG_SUMMARY_SCHEMA,
    "lead_lag_correlations": LEAD_LAG_CORRELATIONS_SCHEMA,
    "lead_lag_regressions": LEAD_LAG_REGRESSIONS_SCHEMA,
    "platform_gap_summary": PLATFORM_GAP_SUMMARY_SCHEMA,
    "platform_gap_timeseries": PLATFORM_GAP_TIMESERIES_SCHEMA,
}


def get_schema(table_name: str) -> pa.Schema:
    try:
        return CLEAN_TABLE_SCHEMAS[table_name]
    except KeyError as error:
        known_tables = ", ".join(sorted(CLEAN_TABLE_SCHEMAS))
        raise KeyError(f"Unknown clean table '{table_name}'. Known tables: {known_tables}") from error


def get_columns(table_name: str) -> list[str]:
    return get_schema(table_name).names


def validate_columns(
    table_name: str,
    columns: list[str] | tuple[str, ...] | set[str],
    *,
    allow_extra: bool = True,
) -> None:
    """Validate that a set of columns satisfies a clean table schema."""

    actual = set(columns)
    expected = set(get_columns(table_name))
    missing = sorted(expected - actual)
    extra = sorted(actual - expected)

    if missing:
        raise ValueError(f"{table_name} is missing required columns: {', '.join(missing)}")
    if extra and not allow_extra:
        raise ValueError(f"{table_name} has unexpected columns: {', '.join(extra)}")
