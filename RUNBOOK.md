# LA Mayoral Prediction Markets Runbook

This runbook documents the operational workflow for moving from reviewed market
configuration to raw archives, reproducible clean outputs, and validated
notebooks.

For the active remaining project checklist, see `codex_docs/NEXT_STEPS.md`.

## Prerequisites

Create the local Python environment and install dependencies:

```bash
make setup
```

Create local environment settings if API credentials or endpoint overrides are
needed:

```bash
cp .env.example .env
```

Do not commit `.env`.

## Command Reference

| Command | What it does | Changes files? | When to use it |
| --- | --- | --- | --- |
| `make setup` | Creates `.venv`, upgrades `pip`, and installs `requirements.txt`. | Yes | First-time setup or rebuilding the local environment. |
| `make doctor` | Checks config, reviewed market status, raw archives, and clean outputs. | No | Before and after collection or reproduction runs. |
| `make discover-preview` | Prints discovered market config candidates without writing them. | No | Before deciding whether discovery results are relevant. |
| `make discover-write` | Writes discovered market identifiers to `config/markets.yaml` for review. | Yes | After previewing discovery output and deciding to update config. |
| `make collect START=YYYY-MM-DD END=YYYY-MM-DD` | Collects configured platform API responses into dated raw archives. | Yes | When adding a new bounded data window under `data/raw/`. |
| `make normalize` | Rebuilds clean Parquet tables from archived raw data. | Yes | After collection or schema/normalization changes. |
| `make analyze` | Regenerates event-study, lead-lag, platform-gap, figure, and report-package outputs from clean tables. | Yes | After clean data or campaign event config changes. |
| `make reproduce` | Runs normalization, analysis, and the automated test suite. | Yes | To rebuild generated outputs and validate the project end to end. |
| `make export-report` | Regenerates the May 6 presentation package from clean artifacts and the deep-dive figure. | Yes | After changing the May 6 report, figure, or supporting analysis outputs. |
| `make test` | Runs the automated `pytest` suite. | No | After code changes or before committing. |
| `make notebooks` | Starts Jupyter Lab in `notebooks/` with the project environment. | No | For interactive notebook review and chart generation. |

## Market Config Review

Market discovery writes candidate records to `config/markets.yaml` with
`reviewed: false`. Before production collection, review each configured market:

- Candidate name is canonical and presentation-ready.
- Token ID, market ID, condition ID, ticker, and event identifiers match the
  intended market.
- Placeholder candidates or ambiguous candidates are either renamed, removed, or
  intentionally retained.
- Closed or inactive markets are included only when they are useful for the
  research question.
- Reviewed records are marked with `reviewed: true`.

Preview discovery without modifying config:

```bash
make discover-preview
```

Write discovered identifiers for review:

```bash
make discover-write
```

Inspect the current project state:

```bash
make doctor
```

## Collection Window

Choose a bounded UTC date range that matches the analysis period. Date-only
values are interpreted as full UTC days by the collector modules.

Examples:

```bash
make collect START=2026-05-01 END=2026-05-07
python -m src.pipeline collect --start 2026-05-01 --end 2026-05-07
```

The Makefile defaults Polymarket price-history collection to `interval=1m` and
`fidelity=10`, which works for multi-day windows. Override with
`POLYMARKET_FIDELITY=...` only after confirming the CLOB API accepts the chosen
range and density.

The Makefile defaults Kalshi candlestick collection to
`KALSHI_PERIOD_INTERVAL=1`. The public API caps the total candlestick count per
request, so the collector splits multi-day Kalshi candle requests into safe
time chunks. Use `KALSHI_PERIOD_INTERVAL=60` or `1440` only when coarser data is
intentional.

The public Polymarket Data API can cap historical trade pagination. If it
returns the offset-cap error after prior pages were archived, the collector logs
a warning, stops trade pagination, and still archives market metadata, price
history, the accepted trade pages, and order books.

Raw API wrapper records are appended under:

```text
data/raw/kalshi/
data/raw/polymarket/
```

Do not manually edit files under `data/raw/`.

## Reproduce Outputs

After raw archives exist, regenerate clean tables, analysis outputs, and tests:

```bash
make reproduce
```

Equivalent direct command:

```bash
python -m src.pipeline reproduce
```

This runs:

```text
src.transform.normalize_kalshi or normalize_polymarket for configured platforms
src.transform.normalize_events
src.analysis.event_study
src.analysis.lead_lag
src.analysis.platform_gaps
src.analysis.debate_deep_dive
src.analysis.debate_report_package
pytest
```

If raw archives are missing, the command should fail early with the missing
platform path and a collection command to run.

## Expected Outputs

Clean, reproducible outputs are written under `data/clean/`:

```text
markets.parquet
contracts.parquet
price_snapshots.parquet
trades.parquet
events.parquet
event_windows.parquet
lead_lag_summary.parquet
lead_lag_correlations.parquet
lead_lag_regressions.parquet
platform_gap_summary.parquet
platform_gap_timeseries.parquet
```

Charts exported from notebooks are written under:

```text
notebooks/figures/
```

The May 6 debate narrative chart is regenerated at
`notebooks/figures/may_6_debate_deep_dive.png`.

The May 6 presentation package is regenerated under:

```text
reports/may_6_debate_2026-05-13/
```

The package contains `index.html`, `may_6_debate_deck.md`,
`speaker_notes.md`, `one_page_brief.md`, `manifest.json`, and a local figure
asset under `assets/`.

Clean Parquet files may be regenerated at any time from raw archives and config.

## Data Artifact Policy

This research repo keeps the first-run data artifacts versioned so results can
be inspected and reproduced without repeating API calls.

- Keep public raw archives for reviewed collection windows under `data/raw/`.
- Keep clean Parquet snapshots under `data/clean/` when they are small enough
  for review; regenerate them with `make reproduce` after code or config
  changes.
- Keep notebook figures under `notebooks/figures/` when they support the
  current analysis checkpoint.
- Keep generated report packages under `reports/` when they are tied to a
  reviewed analysis checkpoint.
- Never commit secrets, private exports, or manually edited raw data.

## Notebook Validation

Open the notebooks in VS Code and select the repository `.venv` interpreter as
the notebook kernel. The notebooks are configured with a `Python (.venv)`
kernelspec.

Run all cells top to bottom:

```text
notebooks/01_market_discovery.ipynb
notebooks/02_debate_event_study.ipynb
notebooks/03_kalshi_vs_polymarket.ipynb
```

Expected notebook behavior:

- Market discovery notebook shows market coverage, candidate price histories,
  missingness, liquidity, spreads, and cross-platform gaps.
- Debate event-study notebook focuses on debate windows and summarizes immediate
  reactions and post-event drift.
- Kalshi vs Polymarket notebook aligns platform prices, plots gaps, runs
  lead-lag analysis, and summarizes platform leadership by candidate.

## Troubleshooting

`make doctor` reports missing raw archives:

Run collection for an explicit date range or place archived raw files under
`data/raw/<platform>/`.

`make reproduce` reports missing config:

Run market discovery, review `config/markets.yaml`, and mark accepted entries
with `reviewed: true`.

Clean tables are empty:

Check whether raw archives exist, whether configured token IDs or tickers match
the raw payloads, and whether the selected date range actually contains price or
trade observations.

Lead-lag analysis is inconclusive:

This is expected when platform overlap is sparse, prices are flat, or the
minimum observation threshold is not met. For multi-day Polymarket price
history, keep the lead-lag forward-fill window at least as wide as the
collection fidelity; the default is 15 minutes to support the current
`POLYMARKET_FIDELITY=10` workflow. Inspect `price_snapshots.parquet` and the
notebook coverage tables before changing thresholds. The persisted outputs are
`lead_lag_summary.parquet`, `lead_lag_correlations.parquet`, and
`lead_lag_regressions.parquet` under `data/clean/`.

Platform-gap outputs are `platform_gap_summary.parquet` and
`platform_gap_timeseries.parquet` under `data/clean/`. Gaps are defined as
Kalshi minus Polymarket after the same candidate-minute alignment.

Notebook import errors:

Confirm VS Code is using the repository `.venv` kernel and that dependencies
were installed with `make setup`.

## Data Provenance

Raw data is append-only and should preserve API responses as received, wrapped
with request and collection metadata.

Clean data is derived and reproducible. When schemas or normalization logic
change, regenerate clean outputs through code rather than editing Parquet files
manually.

Every clean market, contract, price, and trade row should retain enough source
metadata to trace back to the raw archive and endpoint that produced it.
