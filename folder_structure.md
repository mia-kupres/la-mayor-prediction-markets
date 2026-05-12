# Folder Structure

la-mayor-prediction-markets/
  data/
    raw/
      kalshi/
      polymarket/
    clean/
      markets.parquet
      contracts.parquet
      price_snapshots.parquet
      trades.parquet
      events.parquet
      event_windows.parquet
  notebooks/
    01_market_discovery.ipynb
    02_debate_event_study.ipynb
    03_kalshi_vs_polymarket.ipynb
  src/
    collect/
      kalshi.py
      polymarket.py
    transform/
      normalize_kalshi.py
      normalize_polymarket.py
    analysis/
      event_study.py
      lead_lag.py
  config/
    markets.yaml
  README.md
  