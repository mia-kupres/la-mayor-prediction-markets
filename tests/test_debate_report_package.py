"""Tests for the May 6 debate presentation package exporter."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from src.analysis.debate_deep_dive import DEFAULT_EVENT_ID
from src.analysis.debate_report_package import (export_presentation_package,
                                                load_presentation_package_data)


def test_debate_report_package_exports_portable_artifacts(tmp_path: Path) -> None:
    event_start = pd.Timestamp("2026-05-07T00:00:00Z")
    candidates = ("Karen Bass", "Nithya Raman", "Spencer Pratt")
    events_path = tmp_path / "events.parquet"
    event_windows_path = tmp_path / "event_windows.parquet"
    lead_lag_path = tmp_path / "lead_lag_summary.parquet"
    gap_path = tmp_path / "platform_gap_timeseries.parquet"
    figure_path = tmp_path / "source_figure.png"
    output_dir = tmp_path / "package"

    _write_minimal_png(figure_path)
    _events_frame(event_start, candidates).to_parquet(events_path, index=False)
    _event_windows_frame(candidates).to_parquet(event_windows_path, index=False)
    _lead_lag_frame(candidates).to_parquet(lead_lag_path, index=False)
    _gap_timeseries_frame(event_start, candidates).to_parquet(gap_path, index=False)

    data = load_presentation_package_data(
        events_path=events_path,
        event_windows_path=event_windows_path,
        lead_lag_summary_path=lead_lag_path,
        platform_gap_timeseries_path=gap_path,
        figure_path=figure_path,
        report_path=tmp_path / "report.md",
        candidates=candidates,
    )
    written = export_presentation_package(data, output_dir)

    expected = {
        "readme",
        "markdown_deck",
        "html_deck",
        "speaker_notes",
        "one_page_brief",
        "manifest",
        "figure",
    }
    assert set(written) == expected
    for path in written.values():
        assert path.exists()
        assert path.stat().st_size > 0

    deck = written["markdown_deck"].read_text(encoding="utf-8")
    assert "Executive Takeaway" in deck
    assert "+18.5 pp" in deck
    assert "Spencer Pratt" in deck

    html = written["html_deck"].read_text(encoding="utf-8")
    assert "assets/may_6_debate_deep_dive.png" in html
    assert "May 6 LA Mayor Debate" in html

    manifest = json.loads(written["manifest"].read_text(encoding="utf-8"))
    assert manifest["event_id"] == DEFAULT_EVENT_ID
    assert manifest["candidates"] == list(candidates)


def _events_frame(
    event_start: pd.Timestamp,
    candidates: tuple[str, ...],
) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "event_id": DEFAULT_EVENT_ID,
                "event_type": "debate",
                "event_name": "NBC4 and Telemundo 52 Los Angeles mayoral debate",
                "event_time_utc": event_start,
                "event_time_local": "2026-05-06T17:00:00",
                "timezone": "America/Los_Angeles",
                "description": "fixture",
                "source_url": "https://example.test/debate",
                "affected_candidates": list(candidates),
                "importance_score": 5,
                "notes": "fixture",
            }
        ]
    )


def _event_windows_frame(candidates: tuple[str, ...]) -> pd.DataFrame:
    changes = {
        "Karen Bass": {"kalshi": 0.185, "polymarket": 0.185},
        "Nithya Raman": {"kalshi": -0.230, "polymarket": -0.280},
        "Spencer Pratt": {"kalshi": 0.080, "polymarket": 0.100},
    }
    rows = []
    for candidate in candidates:
        for platform in ("kalshi", "polymarket"):
            change_24h = changes[candidate][platform]
            rows.append(
                {
                    "event_id": DEFAULT_EVENT_ID,
                    "platform": platform,
                    "candidate": candidate,
                    "price_t_minus_24h": 0.25,
                    "price_t_minus_6h": 0.25,
                    "price_t_minus_1h": 0.25,
                    "price_t0": 0.30,
                    "price_t_plus_1h": 0.29,
                    "price_t_plus_6h": 0.35,
                    "price_t_plus_24h": 0.30 + change_24h,
                    "price_t_plus_72h": 0.30 + change_24h + 0.02,
                    "volume_before": None,
                    "volume_after": None,
                    "spread_before": None,
                    "spread_after": None,
                    "price_change_1h": -0.01,
                    "price_change_6h": 0.05,
                    "price_change_24h": change_24h,
                    "price_change_72h": change_24h + 0.02,
                    "post_event_drift": change_24h + 0.02,
                }
            )
    return pd.DataFrame(rows)


def _lead_lag_frame(candidates: tuple[str, ...]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "candidate": candidate,
                "conclusion": "kalshi_leads",
                "best_lag_minutes": 7,
                "best_correlation": 0.19,
                "correlation_observations": 100,
                "regression_direction": "kalshi_leads",
                "regression_p_value": 0.001,
                "evidence": "fixture",
            }
            for candidate in candidates
        ]
    )


def _gap_timeseries_frame(
    event_start: pd.Timestamp,
    candidates: tuple[str, ...],
) -> pd.DataFrame:
    rows = []
    for candidate in candidates:
        for offset, gap in [(-6, 0.02), (0, 0.03), (24, 0.04)]:
            rows.append(
                {
                    "candidate": candidate,
                    "timestamp_utc": event_start + pd.Timedelta(hours=offset),
                    "kalshi_price": 0.33 + gap,
                    "polymarket_price": 0.33,
                    "price_gap": gap,
                    "abs_price_gap": abs(gap),
                    "kalshi_observed_at": event_start + pd.Timedelta(hours=offset),
                    "polymarket_observed_at": event_start
                    + pd.Timedelta(hours=offset),
                    "kalshi_age_seconds": 0.0,
                    "polymarket_age_seconds": 0.0,
                }
            )
    return pd.DataFrame(rows)


def _write_minimal_png(path: Path) -> None:
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        b"\x00\x00\x00\rIHDR"
        b"\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
        b"\x00\x00\x00\rIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfeA"
        b"\xe2!\xbc\x00\x00\x00\x00IEND\xaeB`\x82"
    )
