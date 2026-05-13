# LA Mayoral Prediction Markets

This repository is a Python research project for studying prediction-market
efficiency and price discovery in the Los Angeles mayoral race using Kalshi and
Polymarket data.

## Research Question

Do prediction markets incorporate new public information efficiently, and does
one platform lead the other in price discovery?

The project is organized around a reproducible workflow:

```text
Official APIs -> raw archives -> normalized Parquet tables -> DuckDB queries -> notebooks
```

## Data Sources

- Kalshi official API for market metadata, candlesticks, trades, and order books.
- Polymarket official/public APIs for event metadata, markets, token IDs, price
  history, trades, and order books.

Raw data belongs in `data/raw/` and should not be manually edited. Clean
analysis-ready Parquet outputs belong in `data/clean/` and should be regenerated
through code.

## Project Structure

```text
src/collect/      API collection modules
src/transform/    raw-to-clean normalization modules
src/analysis/     event-study and lead-lag utilities
config/           market and project configuration
data/raw/         append-only API archives
data/clean/       generated Parquet tables
notebooks/        exploratory and presentation notebooks
codex_docs/       implementation notes and project briefs
reports/          generated report and presentation packages
```

## Setup

Use Python 3.13:

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

For local credentials or endpoint overrides:

```bash
cp .env.example .env
```

Do not commit `.env`.

## Reproducible Workflow

Inspect whether the repo has reviewed config, raw archives, and clean outputs:

```bash
python -m src.pipeline doctor
```

From a fresh clone with archived raw data already under `data/raw/`, rebuild the
clean tables, analysis outputs, and run tests with:

```bash
python -m src.pipeline reproduce
```

The command fails early with an actionable message if `config/markets.yaml` or
required raw archives are missing. To collect new raw archives first, provide an
explicit date range:

```bash
python -m src.pipeline collect --start YYYY-MM-DD --end YYYY-MM-DD
python -m src.pipeline reproduce
```

Equivalent Makefile shortcuts are available:

```bash
make setup
make doctor
make collect START=YYYY-MM-DD END=YYYY-MM-DD
make reproduce
make export-report
make test
```

See `RUNBOOK.md` for the operational checklist before running production
collection.

## Data Collection

Discover market identifiers first. By default this previews YAML on stdout and
does not update `config/markets.yaml`:

```bash
python -m src.collect.discover_markets --query "los angeles mayor"
```

After reviewing the preview, write discovered identifiers to config:

```bash
python -m src.collect.discover_markets --query "los angeles mayor" --write
```

Discovered records are written with `reviewed: false`. Review candidate names,
tickers, token IDs, and URLs before treating them as canonical inputs for later
collection and normalization.

Run collection modules from the repository root so relative paths resolve
consistently:

```bash
python -m src.pipeline collect --start YYYY-MM-DD --end YYYY-MM-DD
python -m src.collect.kalshi --start YYYY-MM-DD --end YYYY-MM-DD
python -m src.collect.polymarket --start YYYY-MM-DD --end YYYY-MM-DD --fidelity 10
```

These commands append API response wrapper records to dated JSONL.GZ archives
under `data/raw/kalshi/` and `data/raw/polymarket/`. Date-only `--start` and
`--end` values are interpreted as UTC day boundaries, with `--end` covering the
full end date.

Useful collection flags:

```bash
python -m src.collect.kalshi --help
python -m src.collect.polymarket --help
```

Kalshi collection supports market metadata, batch candlesticks, trades, and
order books. Polymarket collection supports Gamma market metadata, CLOB price
history, public Data API trades, and CLOB order books. For multi-day Polymarket
price-history runs, use `POLYMARKET_FIDELITY=10` or higher if the CLOB API
rejects denser requests. If the public Data API reports its historical trade
offset cap after earlier pages were archived, the collector logs a warning and
keeps the valid trade pages.

Kalshi collection defaults to 1-minute candlesticks. The collector splits
multi-day requests into time chunks so each batch stays under the public API
candlestick cap. Override with `KALSHI_PERIOD_INTERVAL=60` or `1440` only when
you intentionally want coarser data.

## Data Transformation

Normalize raw archives into shared clean Parquet schemas:

```bash
python -m src.pipeline normalize
python -m src.transform.normalize_kalshi
python -m src.transform.normalize_polymarket
python -m src.transform.normalize_events
```

When no raw archives exist yet, these commands exit cleanly with an explanatory
message.

Campaign event metadata is maintained in `config/events.yaml` and written to
`data/clean/events.parquet`. Keep each event's `event_time_local` paired with an
explicit IANA timezone, for example `America/Los_Angeles`.

## Analysis

After clean data exists, run reusable analysis modules and notebooks:

```bash
python -m src.pipeline analyze
python -m src.analysis.event_study
python -m src.analysis.lead_lag
python -m src.analysis.platform_gaps
python -m src.analysis.debate_deep_dive
python -m src.analysis.debate_report_package
jupyter lab notebooks/
```

In VS Code, select the repository `.venv` interpreter as the notebook kernel.
The notebooks are configured with a `Python (.venv)` kernelspec and write
exported charts under `notebooks/figures/`.

The event-study command reads `data/clean/price_snapshots.parquet` and
`data/clean/events.parquet`, then writes `data/clean/event_windows.parquet`
with price offsets, pre/post volume and spread summaries, price changes, and
post-event drift.

The lead-lag command aligns Kalshi and Polymarket prices by candidate and
minute, forward-fills within the configured lag horizon, computes
cross-platform gaps, cross-correlations, and directional lagged regressions,
then prints a candidate summary identifying Kalshi leads, Polymarket leads, or
inconclusive evidence. The default forward-fill window is 15 minutes so
multi-day Polymarket price history sampled about every 10 minutes can still
produce returns when a new observation arrives. `make analyze` and
`make reproduce` write `lead_lag_summary.parquet`,
`lead_lag_correlations.parquet`, and `lead_lag_regressions.parquet` under
`data/clean/`.

The platform-gap command uses the same alignment and writes
`platform_gap_summary.parquet` and `platform_gap_timeseries.parquet` under
`data/clean/`. Gaps are defined as Kalshi minus Polymarket.

The debate deep-dive command renders
`notebooks/figures/may_6_debate_deep_dive.png` from clean analysis artifacts.

The debate report package command writes the browser-ready deck, Markdown
deck, speaker notes, one-page brief, manifest, and local figure asset under
`reports/may_6_debate_2026-05-13/`. It can be run directly or with:

```bash
make export-report
```

The notebooks should remain presentation layers over code in `src/analysis/`.

## Testing

```bash
python -m pytest
```

## Limitations

- Clean analysis outputs depend on reviewed market identifiers and collected raw
  archives; placeholder Parquet files may remain empty until collection and
  normalization run against real market data.
- Market identifiers in `config/markets.yaml` must be discovered and reviewed
  before production collection runs.
