"""Smoke tests for the Phase 1 project scaffold."""

from __future__ import annotations

import importlib


def test_phase1_modules_import() -> None:
    module_names = [
        "src.collect.kalshi",
        "src.collect.polymarket",
        "src.transform.normalize_kalshi",
        "src.transform.normalize_polymarket",
        "src.analysis.event_study",
        "src.analysis.lead_lag",
    ]

    for module_name in module_names:
        importlib.import_module(module_name)


def test_normalizers_handle_empty_raw_directories(tmp_path) -> None:
    normalize_kalshi = importlib.import_module("src.transform.normalize_kalshi")
    normalize_polymarket = importlib.import_module("src.transform.normalize_polymarket")

    assert not normalize_kalshi.has_raw_archives(tmp_path / "kalshi")
    assert not normalize_polymarket.has_raw_archives(tmp_path / "polymarket")

    (tmp_path / "kalshi").mkdir()
    (tmp_path / "polymarket").mkdir()

    assert not normalize_kalshi.has_raw_archives(tmp_path / "kalshi")
    assert not normalize_polymarket.has_raw_archives(tmp_path / "polymarket")
