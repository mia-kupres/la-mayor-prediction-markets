"""Tests for reproducible workflow orchestration."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.pipeline import (PipelineError, PipelinePaths, inspect_project,
                          run_collect, run_reproduce)


def test_reproduce_reports_missing_config(tmp_path: Path) -> None:
    paths = PipelinePaths(
        config_path=tmp_path / "missing.yaml",
        raw_root=tmp_path / "raw",
        clean_dir=tmp_path / "clean",
    )

    with pytest.raises(PipelineError, match="Missing"):
        run_reproduce(paths, platform_selection="configured", skip_tests=True)


def test_reproduce_requires_raw_archives_for_configured_platforms(tmp_path: Path) -> None:
    paths = _paths_with_config(tmp_path)

    with pytest.raises(PipelineError, match="Missing raw archives for polymarket"):
        run_reproduce(paths, platform_selection="configured", skip_tests=True)


def test_reproduce_builds_ordered_commands_from_archived_raw(tmp_path: Path) -> None:
    paths = _paths_with_config(tmp_path)
    raw_dir = paths.raw_dir("polymarket")
    raw_dir.mkdir(parents=True)
    (raw_dir / "markets_2026-05-12.jsonl").write_text("", encoding="utf-8")
    commands: list[list[str]] = []

    run_reproduce(
        paths,
        platform_selection="configured",
        runner=lambda command: commands.append(command) or 0,
    )

    modules = [
        command[command.index("-m") + 1]
        for command in commands
        if "-m" in command
    ]
    assert modules == [
        "src.transform.normalize_polymarket",
        "src.transform.normalize_events",
        "src.analysis.event_study",
        "src.analysis.lead_lag",
        "src.analysis.platform_gaps",
        "src.analysis.debate_deep_dive",
        "src.analysis.debate_report_package",
        "pytest",
    ]
    lead_lag_command = commands[3]
    assert lead_lag_command[lead_lag_command.index("--summary-output-path") + 1] == str(
        paths.clean_dir / "lead_lag_summary.parquet"
    )
    assert lead_lag_command[
        lead_lag_command.index("--correlations-output-path") + 1
    ] == str(paths.clean_dir / "lead_lag_correlations.parquet")
    assert lead_lag_command[
        lead_lag_command.index("--regressions-output-path") + 1
    ] == str(paths.clean_dir / "lead_lag_regressions.parquet")
    platform_gap_command = commands[4]
    assert platform_gap_command[
        platform_gap_command.index("--summary-output-path") + 1
    ] == str(paths.clean_dir / "platform_gap_summary.parquet")
    assert platform_gap_command[
        platform_gap_command.index("--timeseries-output-path") + 1
    ] == str(paths.clean_dir / "platform_gap_timeseries.parquet")
    debate_command = commands[5]
    assert debate_command[debate_command.index("--event-windows-path") + 1] == str(
        paths.clean_dir / "event_windows.parquet"
    )
    assert debate_command[
        debate_command.index("--lead-lag-summary-path") + 1
    ] == str(paths.clean_dir / "lead_lag_summary.parquet")
    assert (
        debate_command[debate_command.index("--output-path") + 1]
        == "notebooks/figures/may_6_debate_deep_dive.png"
    )
    package_command = commands[6]
    assert package_command[
        package_command.index("--platform-gap-timeseries-path") + 1
    ] == str(paths.clean_dir / "platform_gap_timeseries.parquet")
    assert (
        package_command[package_command.index("--figure-path") + 1]
        == "notebooks/figures/may_6_debate_deep_dive.png"
    )
    assert (
        package_command[package_command.index("--output-dir") + 1]
        == "reports/may_6_debate_2026-05-13"
    )


def test_collect_uses_configured_platforms(tmp_path: Path) -> None:
    paths = _paths_with_config(tmp_path)
    commands: list[list[str]] = []

    run_collect(
        paths,
        start="2026-05-01",
        end="2026-05-02",
        platform_selection="configured",
        runner=lambda command: commands.append(command) or 0,
    )

    assert len(commands) == 1
    assert commands[0][commands[0].index("-m") + 1] == "src.collect.polymarket"
    assert commands[0][commands[0].index("--start") + 1] == "2026-05-01"
    assert commands[0][commands[0].index("--end") + 1] == "2026-05-02"
    assert commands[0][commands[0].index("--interval") + 1] == "1m"
    assert commands[0][commands[0].index("--fidelity") + 1] == "10"


def test_collect_passes_kalshi_period_interval(tmp_path: Path) -> None:
    paths = _paths_with_config(
        tmp_path,
        """
kalshi:
  markets:
    - candidate: Karen Bass
      ticker: KXMAYORLA-26-KBAS
      reviewed: true
""",
    )
    commands: list[list[str]] = []

    run_collect(
        paths,
        start="2026-05-01",
        end="2026-05-02",
        platform_selection="configured",
        runner=lambda command: commands.append(command) or 0,
    )

    assert len(commands) == 1
    assert commands[0][commands[0].index("-m") + 1] == "src.collect.kalshi"
    assert commands[0][commands[0].index("--period-interval") + 1] == "1"


def test_inspect_project_reports_unreviewed_and_raw_status(tmp_path: Path) -> None:
    paths = _paths_with_config(tmp_path)
    raw_dir = paths.raw_dir("polymarket")
    raw_dir.mkdir(parents=True)
    (raw_dir / "markets_2026-05-12.jsonl.gz").write_text("", encoding="utf-8")

    report = inspect_project(paths)

    assert report.config_exists is True
    assert report.configured_platforms == ("polymarket",)
    assert report.unreviewed_markets == 1
    assert report.raw_archives == {"kalshi": False, "polymarket": True}


def _paths_with_config(tmp_path: Path, config_text: str | None = None) -> PipelinePaths:
    config_path = tmp_path / "config" / "markets.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(
        config_text
        or """
polymarket:
  markets:
    - candidate: Karen Bass
      token_id: "token-1"
      market_id: "market-1"
      reviewed: false
""",
        encoding="utf-8",
    )
    return PipelinePaths(
        config_path=config_path,
        raw_root=tmp_path / "raw",
        clean_dir=tmp_path / "clean",
    )
