"""Lightweight orchestration for reproducible project workflows."""

from __future__ import annotations

import argparse
import shlex
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from src.common.config import ProjectConfig, load_project_config
from src.common.logging import configure_logging, get_logger
from src.transform.common import has_raw_archives

LOGGER = get_logger(__name__)

DEFAULT_CONFIG_PATH = Path("config/markets.yaml")
DEFAULT_RAW_ROOT = Path("data/raw")
DEFAULT_CLEAN_DIR = Path("data/clean")

Command = list[str]
Runner = Callable[[Command], int]


class PipelineError(RuntimeError):
    """Raised when a reproducible workflow cannot start safely."""


@dataclass(frozen=True)
class PipelinePaths:
    config_path: Path = DEFAULT_CONFIG_PATH
    raw_root: Path = DEFAULT_RAW_ROOT
    clean_dir: Path = DEFAULT_CLEAN_DIR

    def raw_dir(self, platform: str) -> Path:
        return self.raw_root / platform


@dataclass(frozen=True)
class DoctorReport:
    config_exists: bool
    configured_platforms: tuple[str, ...]
    unreviewed_markets: int
    raw_archives: dict[str, bool]
    clean_outputs: dict[str, bool]

    @property
    def ok(self) -> bool:
        return self.config_exists and bool(self.configured_platforms)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run reproducible LA mayoral prediction-market workflows."
    )
    parser.add_argument("--config-path", default=str(DEFAULT_CONFIG_PATH))
    parser.add_argument("--raw-root", default=str(DEFAULT_RAW_ROOT))
    parser.add_argument("--clean-dir", default=str(DEFAULT_CLEAN_DIR))

    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser(
        "doctor",
        help="Inspect config, raw archives, and clean outputs without changing data.",
    )

    collect = subparsers.add_parser(
        "collect",
        help="Collect raw API archives for configured markets.",
    )
    collect.add_argument("--start", required=True, help="Start date or UTC timestamp.")
    collect.add_argument("--end", required=True, help="End date or UTC timestamp.")
    collect.add_argument(
        "--platform",
        choices=("all", "configured", "kalshi", "polymarket"),
        default="configured",
    )
    collect.add_argument(
        "--kalshi-period-interval",
        type=int,
        default=1,
        help="Kalshi candlestick interval in minutes.",
    )
    collect.add_argument(
        "--polymarket-interval",
        default="1m",
        help="Polymarket CLOB price-history interval.",
    )
    collect.add_argument(
        "--polymarket-fidelity",
        type=int,
        default=10,
        help="Polymarket CLOB price-history fidelity in minutes.",
    )

    normalize = subparsers.add_parser(
        "normalize",
        help="Regenerate clean Parquet tables from archived raw data.",
    )
    normalize.add_argument(
        "--platform",
        choices=("all", "configured", "kalshi", "polymarket"),
        default="configured",
    )
    normalize.add_argument(
        "--allow-missing-raw",
        action="store_true",
        help="Skip platforms without raw archives instead of failing.",
    )

    subparsers.add_parser(
        "analyze",
        help="Run reusable analysis outputs from clean Parquet inputs.",
    )

    reproduce = subparsers.add_parser(
        "reproduce",
        help="Run normalize, event normalization, analysis, and tests from archived raw data.",
    )
    reproduce.add_argument(
        "--platform",
        choices=("all", "configured", "kalshi", "polymarket"),
        default="configured",
    )
    reproduce.add_argument(
        "--skip-tests",
        action="store_true",
        help="Do not run pytest after rebuilding clean and analysis outputs.",
    )
    reproduce.add_argument(
        "--allow-missing-raw",
        action="store_true",
        help="Skip platforms without raw archives instead of failing.",
    )
    return parser


def build_paths(args: argparse.Namespace) -> PipelinePaths:
    return PipelinePaths(
        config_path=Path(args.config_path),
        raw_root=Path(args.raw_root),
        clean_dir=Path(args.clean_dir),
    )


def load_config_or_raise(config_path: Path) -> ProjectConfig:
    if not config_path.exists():
        raise PipelineError(
            f"Missing {config_path}. Run "
            "`python -m src.collect.discover_markets --query \"los angeles mayor\" --write`, "
            "then review discovered market entries before collecting data."
        )
    return load_project_config(config_path)


def configured_platforms(config: ProjectConfig) -> tuple[str, ...]:
    platforms: list[str] = []
    if config.kalshi.markets:
        platforms.append("kalshi")
    if config.polymarket.markets:
        platforms.append("polymarket")
    return tuple(platforms)


def selected_platforms(config: ProjectConfig, selection: str) -> tuple[str, ...]:
    if selection == "all":
        return ("kalshi", "polymarket")
    if selection in {"kalshi", "polymarket"}:
        return (selection,)

    platforms = configured_platforms(config)
    if not platforms:
        raise PipelineError(
            "No markets are configured in config/markets.yaml. Run discovery, "
            "review candidates and identifiers, then rerun this command."
        )
    return platforms


def count_unreviewed_markets(config: ProjectConfig) -> int:
    return sum(not market.reviewed for market in config.kalshi.markets) + sum(
        not market.reviewed for market in config.polymarket.markets
    )


def inspect_project(paths: PipelinePaths) -> DoctorReport:
    config_exists = paths.config_path.exists()
    if config_exists:
        config = load_project_config(paths.config_path)
        platforms = configured_platforms(config)
        unreviewed = count_unreviewed_markets(config)
    else:
        platforms = ()
        unreviewed = 0

    raw_archives = {
        platform: has_raw_archives(paths.raw_dir(platform))
        for platform in ("kalshi", "polymarket")
    }
    clean_outputs = {
        name: _usable_file(paths.clean_dir / f"{name}.parquet")
        for name in (
            "markets",
            "contracts",
            "price_snapshots",
            "trades",
            "events",
            "event_windows",
            "lead_lag_summary",
            "lead_lag_correlations",
            "lead_lag_regressions",
            "platform_gap_summary",
            "platform_gap_timeseries",
        )
    }
    return DoctorReport(
        config_exists=config_exists,
        configured_platforms=platforms,
        unreviewed_markets=unreviewed,
        raw_archives=raw_archives,
        clean_outputs=clean_outputs,
    )


def print_doctor_report(report: DoctorReport, paths: PipelinePaths) -> None:
    print(f"config: {'ok' if report.config_exists else 'missing'} ({paths.config_path})")
    configured = ", ".join(report.configured_platforms) or "none"
    print(f"configured platforms: {configured}")
    print(f"unreviewed market entries: {report.unreviewed_markets}")

    for platform, present in report.raw_archives.items():
        status = "present" if present else "missing"
        print(f"raw {platform}: {status} ({paths.raw_dir(platform)})")

    for table_name, present in report.clean_outputs.items():
        status = "present" if present else "missing/empty"
        print(f"clean {table_name}: {status} ({paths.clean_dir / f'{table_name}.parquet'})")


def validate_raw_archives(
    paths: PipelinePaths,
    platforms: Sequence[str],
    *,
    allow_missing: bool = False,
) -> tuple[str, ...]:
    available = [
        platform for platform in platforms if has_raw_archives(paths.raw_dir(platform))
    ]
    missing = [platform for platform in platforms if platform not in available]
    if missing and not allow_missing:
        missing_text = ", ".join(str(paths.raw_dir(platform)) for platform in missing)
        platform_text = ", ".join(missing)
        raise PipelineError(
            f"Missing raw archives for {platform_text}: {missing_text}. "
            "Collect data with `python -m src.pipeline collect --start YYYY-MM-DD --end YYYY-MM-DD` "
            "or place archived JSONL/JSONL.GZ API responses under data/raw/<platform>/."
        )
    if not available and allow_missing:
        LOGGER.warning("No raw archives found for selected platforms; skipping platform normalization.")
    return tuple(available)


def collect_commands(
    paths: PipelinePaths,
    platforms: Sequence[str],
    *,
    start: str,
    end: str,
    kalshi_period_interval: int = 1,
    polymarket_interval: str = "1m",
    polymarket_fidelity: int = 10,
) -> list[Command]:
    commands: list[Command] = []
    for platform in platforms:
        command = [
            sys.executable,
            "-m",
            f"src.collect.{platform}",
            "--start",
            start,
            "--end",
            end,
            "--config-path",
            str(paths.config_path),
            "--raw-dir",
            str(paths.raw_dir(platform)),
        ]
        if platform == "kalshi":
            command.extend(
                [
                    "--period-interval",
                    str(kalshi_period_interval),
                ]
            )
        if platform == "polymarket":
            command.extend(
                [
                    "--interval",
                    polymarket_interval,
                    "--fidelity",
                    str(polymarket_fidelity),
                ]
            )
        commands.append(command)
    return commands


def normalize_commands(
    paths: PipelinePaths,
    platforms: Sequence[str],
) -> list[Command]:
    return [
        [
            sys.executable,
            "-m",
            f"src.transform.normalize_{platform}",
            "--raw-dir",
            str(paths.raw_dir(platform)),
            "--clean-dir",
            str(paths.clean_dir),
            "--config-path",
            str(paths.config_path),
        ]
        for platform in platforms
    ]


def analysis_commands(paths: PipelinePaths) -> list[Command]:
    return [
        [
            sys.executable,
            "-m",
            "src.transform.normalize_events",
            "--config-path",
            str(paths.config_path),
        ],
        [
            sys.executable,
            "-m",
            "src.analysis.event_study",
            "--price-path",
            str(paths.clean_dir / "price_snapshots.parquet"),
            "--events-path",
            str(paths.clean_dir / "events.parquet"),
            "--output-path",
            str(paths.clean_dir / "event_windows.parquet"),
        ],
        [
            sys.executable,
            "-m",
            "src.analysis.lead_lag",
            "--price-path",
            str(paths.clean_dir / "price_snapshots.parquet"),
            "--summary-output-path",
            str(paths.clean_dir / "lead_lag_summary.parquet"),
            "--correlations-output-path",
            str(paths.clean_dir / "lead_lag_correlations.parquet"),
            "--regressions-output-path",
            str(paths.clean_dir / "lead_lag_regressions.parquet"),
        ],
        [
            sys.executable,
            "-m",
            "src.analysis.platform_gaps",
            "--price-path",
            str(paths.clean_dir / "price_snapshots.parquet"),
            "--summary-output-path",
            str(paths.clean_dir / "platform_gap_summary.parquet"),
            "--timeseries-output-path",
            str(paths.clean_dir / "platform_gap_timeseries.parquet"),
        ],
        [
            sys.executable,
            "-m",
            "src.analysis.debate_deep_dive",
            "--price-path",
            str(paths.clean_dir / "price_snapshots.parquet"),
            "--events-path",
            str(paths.clean_dir / "events.parquet"),
            "--event-windows-path",
            str(paths.clean_dir / "event_windows.parquet"),
            "--lead-lag-summary-path",
            str(paths.clean_dir / "lead_lag_summary.parquet"),
            "--output-path",
            "notebooks/figures/may_6_debate_deep_dive.png",
        ],
        [
            sys.executable,
            "-m",
            "src.analysis.debate_report_package",
            "--events-path",
            str(paths.clean_dir / "events.parquet"),
            "--event-windows-path",
            str(paths.clean_dir / "event_windows.parquet"),
            "--lead-lag-summary-path",
            str(paths.clean_dir / "lead_lag_summary.parquet"),
            "--platform-gap-timeseries-path",
            str(paths.clean_dir / "platform_gap_timeseries.parquet"),
            "--figure-path",
            "notebooks/figures/may_6_debate_deep_dive.png",
            "--report-path",
            "codex_docs/MAY_6_DEBATE_REPORT_2026-05-13.md",
            "--output-dir",
            "reports/may_6_debate_2026-05-13",
        ],
    ]


def test_commands() -> list[Command]:
    return [[sys.executable, "-m", "pytest"]]


def run_commands(commands: Sequence[Command], runner: Runner | None = None) -> None:
    command_runner = runner or _subprocess_runner
    for command in commands:
        LOGGER.info("Running: %s", shlex.join(command))
        status = command_runner(command)
        if status != 0:
            raise PipelineError(
                f"Command failed with exit code {status}: {shlex.join(command)}"
            )


def run_collect(
    paths: PipelinePaths,
    *,
    start: str,
    end: str,
    platform_selection: str,
    kalshi_period_interval: int = 1,
    polymarket_interval: str = "1m",
    polymarket_fidelity: int = 10,
    runner: Runner | None = None,
) -> None:
    config = load_config_or_raise(paths.config_path)
    platforms = selected_platforms(config, platform_selection)
    run_commands(
        collect_commands(
            paths,
            platforms,
            start=start,
            end=end,
            kalshi_period_interval=kalshi_period_interval,
            polymarket_interval=polymarket_interval,
            polymarket_fidelity=polymarket_fidelity,
        ),
        runner,
    )


def run_normalize(
    paths: PipelinePaths,
    *,
    platform_selection: str,
    allow_missing_raw: bool = False,
    runner: Runner | None = None,
) -> None:
    config = load_config_or_raise(paths.config_path)
    platforms = selected_platforms(config, platform_selection)
    platforms_with_raw = validate_raw_archives(
        paths,
        platforms,
        allow_missing=allow_missing_raw,
    )
    run_commands(normalize_commands(paths, platforms_with_raw), runner)


def run_analyze(
    paths: PipelinePaths,
    *,
    runner: Runner | None = None,
) -> None:
    load_config_or_raise(paths.config_path)
    run_commands(analysis_commands(paths), runner)


def run_reproduce(
    paths: PipelinePaths,
    *,
    platform_selection: str,
    allow_missing_raw: bool = False,
    skip_tests: bool = False,
    runner: Runner | None = None,
) -> None:
    config = load_config_or_raise(paths.config_path)
    platforms = selected_platforms(config, platform_selection)
    platforms_with_raw = validate_raw_archives(
        paths,
        platforms,
        allow_missing=allow_missing_raw,
    )
    commands = [
        *normalize_commands(paths, platforms_with_raw),
        *analysis_commands(paths),
    ]
    if not skip_tests:
        commands.extend(test_commands())
    run_commands(commands, runner)


def _subprocess_runner(command: Command) -> int:
    return subprocess.run(command, check=False).returncode


def _usable_file(path: Path) -> bool:
    return path.exists() and path.stat().st_size > 0


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    args = build_parser().parse_args(argv)
    paths = build_paths(args)

    try:
        if args.command == "doctor":
            report = inspect_project(paths)
            print_doctor_report(report, paths)
            return 0 if report.ok else 1

        if args.command == "collect":
            run_collect(
                paths,
                start=args.start,
                end=args.end,
                platform_selection=args.platform,
                kalshi_period_interval=args.kalshi_period_interval,
                polymarket_interval=args.polymarket_interval,
                polymarket_fidelity=args.polymarket_fidelity,
            )
        elif args.command == "normalize":
            run_normalize(
                paths,
                platform_selection=args.platform,
                allow_missing_raw=args.allow_missing_raw,
            )
        elif args.command == "analyze":
            run_analyze(paths)
        elif args.command == "reproduce":
            run_reproduce(
                paths,
                platform_selection=args.platform,
                allow_missing_raw=args.allow_missing_raw,
                skip_tests=args.skip_tests,
            )
        else:
            raise PipelineError(f"Unknown command: {args.command}")
    except PipelineError as error:
        LOGGER.error("%s", error)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
