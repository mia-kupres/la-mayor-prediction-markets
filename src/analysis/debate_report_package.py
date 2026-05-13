"""Export a presentation package for the May 6 debate report."""

from __future__ import annotations

import argparse
import html
import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from src.analysis.debate_deep_dive import DEFAULT_CANDIDATES, DEFAULT_EVENT_ID
from src.analysis.event_study import EVENT_WINDOWS_PATH, EVENTS_PATH
from src.analysis.lead_lag import LEAD_LAG_SUMMARY_PATH
from src.analysis.platform_gaps import PLATFORM_GAP_TIMESERIES_PATH
from src.common.logging import configure_logging, get_logger
from src.transform.common import read_clean_table

LOGGER = get_logger(__name__)

DEFAULT_FIGURE_PATH = Path("notebooks/figures/may_6_debate_deep_dive.png")
DEFAULT_REPORT_PATH = Path("codex_docs/MAY_6_DEBATE_REPORT_2026-05-13.md")
DEFAULT_OUTPUT_DIR = Path("reports/may_6_debate_2026-05-13")
LOCAL_TIMEZONE = ZoneInfo("America/Los_Angeles")

ASSET_FIGURE_NAME = "may_6_debate_deep_dive.png"
DECK_MD_NAME = "may_6_debate_deck.md"
HTML_NAME = "index.html"
NOTES_NAME = "speaker_notes.md"
BRIEF_NAME = "one_page_brief.md"
MANIFEST_NAME = "manifest.json"


@dataclass(frozen=True)
class PresentationPackageData:
    """Data needed to render the May 6 presentation package."""

    event_id: str
    event_name: str
    event_start_utc: pd.Timestamp
    event_end_utc: pd.Timestamp
    source_url: str
    candidates: tuple[str, ...]
    event_windows: pd.DataFrame
    lead_lag_summary: pd.DataFrame
    debate_gap_summary: pd.DataFrame
    events_path: Path
    event_windows_path: Path
    lead_lag_summary_path: Path
    platform_gap_timeseries_path: Path
    figure_path: Path
    report_path: Path


@dataclass(frozen=True)
class Slide:
    """One presentation slide in Markdown and HTML form."""

    title: str
    markdown_body: str
    html_body: str
    speaker_notes: str


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Export presentation artifacts for the May 6 debate report."
    )
    parser.add_argument("--events-path", default=str(EVENTS_PATH))
    parser.add_argument("--event-windows-path", default=str(EVENT_WINDOWS_PATH))
    parser.add_argument("--lead-lag-summary-path", default=str(LEAD_LAG_SUMMARY_PATH))
    parser.add_argument(
        "--platform-gap-timeseries-path",
        default=str(PLATFORM_GAP_TIMESERIES_PATH),
    )
    parser.add_argument("--figure-path", default=str(DEFAULT_FIGURE_PATH))
    parser.add_argument("--report-path", default=str(DEFAULT_REPORT_PATH))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument("--event-id", default=DEFAULT_EVENT_ID)
    parser.add_argument(
        "--candidate",
        action="append",
        dest="candidates",
        help="Candidate to include. Repeat to include multiple candidates.",
    )
    return parser


def load_presentation_package_data(
    *,
    events_path: Path | str = EVENTS_PATH,
    event_windows_path: Path | str = EVENT_WINDOWS_PATH,
    lead_lag_summary_path: Path | str = LEAD_LAG_SUMMARY_PATH,
    platform_gap_timeseries_path: Path | str = PLATFORM_GAP_TIMESERIES_PATH,
    figure_path: Path | str = DEFAULT_FIGURE_PATH,
    report_path: Path | str = DEFAULT_REPORT_PATH,
    event_id: str = DEFAULT_EVENT_ID,
    candidates: tuple[str, ...] | list[str] = DEFAULT_CANDIDATES,
) -> PresentationPackageData:
    """Load clean artifacts and summarize the May 6 report package inputs."""

    candidate_tuple = tuple(candidates)
    event = _select_event(read_clean_table(Path(events_path), "events"), event_id)
    event_start = pd.Timestamp(event["event_time_utc"]).tz_convert("UTC")
    event_end = event_start + pd.Timedelta(hours=1)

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

    gap_timeseries = read_clean_table(
        Path(platform_gap_timeseries_path),
        "platform_gap_timeseries",
    )
    debate_gap_summary = summarize_debate_gap_window(
        gap_timeseries,
        event_start_utc=event_start,
        candidates=candidate_tuple,
    )

    return PresentationPackageData(
        event_id=event_id,
        event_name=str(event["event_name"]),
        event_start_utc=event_start,
        event_end_utc=event_end,
        source_url=str(event["source_url"]),
        candidates=candidate_tuple,
        event_windows=event_windows,
        lead_lag_summary=lead_lag,
        debate_gap_summary=debate_gap_summary,
        events_path=Path(events_path),
        event_windows_path=Path(event_windows_path),
        lead_lag_summary_path=Path(lead_lag_summary_path),
        platform_gap_timeseries_path=Path(platform_gap_timeseries_path),
        figure_path=Path(figure_path),
        report_path=Path(report_path),
    )


def summarize_debate_gap_window(
    gap_timeseries: pd.DataFrame,
    *,
    event_start_utc: pd.Timestamp,
    candidates: tuple[str, ...],
    pre_hours: int = 6,
    post_hours: int = 24,
) -> pd.DataFrame:
    """Summarize platform gaps from t-pre_hours through t+post_hours."""

    columns = [
        "candidate",
        "observations",
        "mean_gap",
        "median_gap",
        "mean_abs_gap",
        "max_abs_gap",
        "first_gap",
        "last_gap",
    ]
    if gap_timeseries.empty:
        return pd.DataFrame(columns=columns)

    frame = gap_timeseries.copy()
    frame["timestamp_utc"] = pd.to_datetime(
        frame["timestamp_utc"],
        utc=True,
        errors="coerce",
    )
    for column in ("price_gap", "abs_price_gap"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")

    start = event_start_utc - pd.Timedelta(hours=pre_hours)
    end = event_start_utc + pd.Timedelta(hours=post_hours)
    frame = frame[
        frame["candidate"].isin(candidates)
        & (frame["timestamp_utc"] >= start)
        & (frame["timestamp_utc"] <= end)
    ].dropna(subset=["candidate", "timestamp_utc", "price_gap"])

    rows = []
    for candidate in candidates:
        group = frame[frame["candidate"] == candidate].sort_values("timestamp_utc")
        if group.empty:
            continue
        rows.append(
            {
                "candidate": candidate,
                "observations": int(group["price_gap"].count()),
                "mean_gap": float(group["price_gap"].mean()),
                "median_gap": float(group["price_gap"].median()),
                "mean_abs_gap": float(group["price_gap"].abs().mean()),
                "max_abs_gap": float(group["price_gap"].abs().max()),
                "first_gap": float(group["price_gap"].iloc[0]),
                "last_gap": float(group["price_gap"].iloc[-1]),
            }
        )
    return pd.DataFrame(rows, columns=columns)


def export_presentation_package(
    data: PresentationPackageData,
    output_dir: Path | str = DEFAULT_OUTPUT_DIR,
) -> dict[str, Path]:
    """Write all presentation package artifacts."""

    package_dir = Path(output_dir)
    asset_dir = package_dir / "assets"
    asset_dir.mkdir(parents=True, exist_ok=True)

    if not data.figure_path.exists():
        raise FileNotFoundError(f"Missing debate figure: {data.figure_path}")

    asset_figure = asset_dir / ASSET_FIGURE_NAME
    shutil.copy2(data.figure_path, asset_figure)

    slides = build_slides(data)
    written = {
        "readme": package_dir / "README.md",
        "markdown_deck": package_dir / DECK_MD_NAME,
        "html_deck": package_dir / HTML_NAME,
        "speaker_notes": package_dir / NOTES_NAME,
        "one_page_brief": package_dir / BRIEF_NAME,
        "manifest": package_dir / MANIFEST_NAME,
        "figure": asset_figure,
    }
    written["readme"].write_text(build_package_readme(data), encoding="utf-8")
    written["markdown_deck"].write_text(build_markdown_deck(slides), encoding="utf-8")
    written["html_deck"].write_text(build_html_deck(slides), encoding="utf-8")
    written["speaker_notes"].write_text(build_speaker_notes(slides), encoding="utf-8")
    written["one_page_brief"].write_text(build_one_page_brief(data), encoding="utf-8")
    written["manifest"].write_text(
        json.dumps(build_manifest(data, written), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return written


def build_slides(data: PresentationPackageData) -> list[Slide]:
    """Build the presentation deck from report data."""

    local_date = _format_local_date(data.event_start_utc)
    slides = [
        Slide(
            title="May 6 LA Mayor Debate",
            markdown_body=(
                "Prediction-market reaction across Kalshi and Polymarket\n\n"
                f"- Event: {data.event_name}\n"
                f"- Time: {local_date}, 5:00-6:00 PM PDT\n"
                "- Candidates: Karen Bass, Nithya Raman, Spencer Pratt"
            ),
            html_body=(
                "<p class=\"subtitle\">Prediction-market reaction across Kalshi "
                "and Polymarket</p>"
                "<ul>"
                f"<li>Event: {html.escape(data.event_name)}</li>"
                f"<li>Time: {html.escape(local_date)}, 5:00-6:00 PM PDT</li>"
                "<li>Candidates: Karen Bass, Nithya Raman, Spencer Pratt</li>"
                "</ul>"
            ),
            speaker_notes=(
                "Open with the event definition. The analysis uses the debate "
                "start as the timestamp and treats the scheduled debate hour as "
                "the event period."
            ),
        ),
        Slide(
            title="Executive Takeaway",
            markdown_body=_bullets_md(
                [
                    "Both platforms repriced Bass and Pratt upward after the debate.",
                    "Both platforms repriced Raman sharply downward.",
                    "The main signal is visible from +6h through +72h, not at +1h.",
                    "This is market-reaction evidence, not a causal estimate.",
                ]
            ),
            html_body=_bullets_html(
                [
                    "Both platforms repriced Bass and Pratt upward after the debate.",
                    "Both platforms repriced Raman sharply downward.",
                    "The main signal is visible from +6h through +72h, not at +1h.",
                    "This is market-reaction evidence, not a causal estimate.",
                ]
            ),
            speaker_notes=(
                "Keep the conclusion cautious. The report supports a post-debate "
                "repricing narrative, but not a debate-only causal claim."
            ),
        ),
        Slide(
            title="Event Anchor And Scope",
            markdown_body=_event_scope_table_md(data),
            html_body=_event_scope_table_html(data),
            speaker_notes=(
                "The strict debate hour makes this cleaner than softer campaign "
                "news timestamps. The +1h mark is the scheduled end of the debate."
            ),
        ),
        Slide(
            title="Core Figure",
            markdown_body=(
                "![May 6 debate deep dive](assets/"
                f"{ASSET_FIGURE_NAME})\n\n"
                "The shaded band is the scheduled debate hour; the dotted marker "
                "is +24h."
            ),
            html_body=(
                f"<img class=\"chart\" src=\"assets/{ASSET_FIGURE_NAME}\" "
                "alt=\"May 6 debate deep dive\">"
                "<p class=\"caption\">The shaded band is the scheduled debate "
                "hour; the dotted marker is +24h.</p>"
            ),
            speaker_notes=(
                "Use this slide as the main visual. It shows the candidate price "
                "paths and the Kalshi-minus-Polymarket gap in one place."
            ),
        ),
        Slide(
            title="Event-Window Moves",
            markdown_body=(
                "Price changes are probability-point moves relative to debate "
                "start.\n\n"
                + _event_window_table_md(data)
            ),
            html_body=(
                "<p>Price changes are probability-point moves relative to debate "
                "start.</p>"
                + _event_window_table_html(data)
            ),
            speaker_notes=(
                "Point out that Bass and Pratt are up by 24 hours on both "
                "platforms, while Raman is down on both platforms."
            ),
        ),
        candidate_slide(data, "Karen Bass"),
        candidate_slide(data, "Nithya Raman"),
        candidate_slide(data, "Spencer Pratt"),
        Slide(
            title="Timing And Platform Gaps",
            markdown_body=(
                "Lead-lag labels use the full May 1-12 window. Gap summaries use "
                "t-6h through t+24h around the debate.\n\n"
                + _lead_lag_table_md(data)
                + "\n\n"
                + _gap_summary_table_md(data)
            ),
            html_body=(
                "<p>Lead-lag labels use the full May 1-12 window. Gap summaries "
                "use t-6h through t+24h around the debate.</p>"
                + _lead_lag_table_html(data)
                + _gap_summary_table_html(data)
            ),
            speaker_notes=(
                "Bass and Raman are the strongest timing cases. Pratt has a "
                "positive move but weaker lead-lag support and a larger caveat."
            ),
        ),
        Slide(
            title="Limits And Next Work",
            markdown_body=_bullets_md(
                [
                    "No causal estimate of the debate effect.",
                    "Pratt overlaps the Guardian AI-ad report later that evening.",
                    "Volume conclusions are not supported by the current event table.",
                    "Current follow-up ends with the May 1-12 collection window.",
                    "Next work: extend collection beyond May 12 and rerun the package.",
                ]
            ),
            html_body=_bullets_html(
                [
                    "No causal estimate of the debate effect.",
                    "Pratt overlaps the Guardian AI-ad report later that evening.",
                    "Volume conclusions are not supported by the current event table.",
                    "Current follow-up ends with the May 1-12 collection window.",
                    "Next work: extend collection beyond May 12 and rerun the package.",
                ]
            ),
            speaker_notes=(
                "Close by separating a useful market narrative from overclaiming. "
                "The natural next analysis is a longer post-May-12 collection."
            ),
        ),
    ]
    return slides


def candidate_slide(data: PresentationPackageData, candidate: str) -> Slide:
    rows = data.event_windows[data.event_windows["candidate"] == candidate]
    kalshi = _platform_row(rows, "kalshi")
    polymarket = _platform_row(rows, "polymarket")
    lead = _lead_row(data, candidate)
    gap = _gap_row(data, candidate)

    if candidate == "Karen Bass":
        framing = (
            "Cleanest positive reaction case: a small one-hour dip followed by "
            "large gains on both platforms."
        )
    elif candidate == "Nithya Raman":
        framing = (
            "Cleanest negative reaction case: large declines on both platforms "
            "by +6h, +24h, and +72h."
        )
    else:
        framing = (
            "Positive repricing case, but less clean because the window overlaps "
            "separate campaign news."
        )

    bullets = [
        framing,
        (
            f"Kalshi: 24h {_pp(kalshi.get('price_change_24h'))}, "
            f"72h {_pp(kalshi.get('price_change_72h'))}."
        ),
        (
            f"Polymarket: 24h {_pp(polymarket.get('price_change_24h'))}, "
            f"72h {_pp(polymarket.get('price_change_72h'))}."
        ),
        _lead_lag_sentence(lead),
        _gap_sentence(gap),
    ]
    return Slide(
        title=candidate,
        markdown_body=_bullets_md(bullets),
        html_body=_bullets_html(bullets),
        speaker_notes=(
            f"For {candidate}, emphasize the direction and the caveat. "
            "Use 24-hour and 72-hour windows as the main evidence."
        ),
    )


def build_markdown_deck(slides: list[Slide]) -> str:
    parts = []
    for slide in slides:
        parts.append(f"# {slide.title}\n\n{slide.markdown_body.strip()}")
    return "\n\n---\n\n".join(parts) + "\n"


def build_html_deck(slides: list[Slide]) -> str:
    slide_sections = "\n".join(
        (
            "<section class=\"slide\">"
            f"<h1>{html.escape(slide.title)}</h1>"
            f"{slide.html_body}"
            "</section>"
        )
        for slide in slides
    )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>May 6 LA Mayor Debate Presentation</title>
  <style>
    :root {{
      color-scheme: light;
      --ink: #15191f;
      --muted: #5d6775;
      --line: #cfd7e3;
      --accent: #1764ab;
      --paper: #ffffff;
      --band: #f3f6fa;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: Arial, Helvetica, sans-serif;
      color: var(--ink);
      background: #dfe5ee;
    }}
    .slide {{
      width: min(1180px, calc(100vw - 48px));
      min-height: 664px;
      margin: 24px auto;
      padding: 54px 64px;
      background: var(--paper);
      border: 1px solid var(--line);
      box-shadow: 0 8px 28px rgba(30, 42, 58, 0.14);
      page-break-after: always;
    }}
    h1 {{
      margin: 0 0 26px;
      font-size: 42px;
      line-height: 1.08;
      letter-spacing: 0;
      color: #10151c;
    }}
    .subtitle {{
      font-size: 25px;
      line-height: 1.35;
      color: var(--accent);
      margin-top: -8px;
    }}
    p, li {{
      font-size: 24px;
      line-height: 1.36;
    }}
    ul {{
      margin: 0;
      padding-left: 30px;
    }}
    li + li {{
      margin-top: 12px;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      margin-top: 16px;
      font-size: 18px;
    }}
    th, td {{
      padding: 10px 11px;
      border-bottom: 1px solid var(--line);
      text-align: left;
      vertical-align: top;
    }}
    th {{
      background: var(--band);
      font-weight: 700;
    }}
    td.num, th.num {{
      text-align: right;
      white-space: nowrap;
    }}
    .chart {{
      display: block;
      width: 100%;
      max-height: 500px;
      object-fit: contain;
      border: 1px solid var(--line);
      background: #fff;
    }}
    .caption {{
      margin-top: 12px;
      font-size: 18px;
      color: var(--muted);
    }}
    a {{ color: var(--accent); }}
    @media print {{
      body {{ background: #fff; }}
      .slide {{
        width: 100%;
        min-height: 7.5in;
        margin: 0;
        border: 0;
        box-shadow: none;
      }}
      @page {{ size: landscape; margin: 0.35in; }}
    }}
  </style>
</head>
<body>
{slide_sections}
</body>
</html>
"""


def build_speaker_notes(slides: list[Slide]) -> str:
    lines = ["# May 6 Debate Speaker Notes", ""]
    for index, slide in enumerate(slides, start=1):
        lines.extend(
            [
                f"## Slide {index}: {slide.title}",
                "",
                slide.speaker_notes,
                "",
            ]
        )
    return "\n".join(lines)


def build_one_page_brief(data: PresentationPackageData) -> str:
    return (
        "# May 6 Debate One-Page Brief\n\n"
        "## Core Message\n\n"
        "After the May 6 NBC4/Telemundo debate, both platforms repriced Bass "
        "and Pratt upward and Raman downward. The strongest movement appears "
        "from +6h through +72h, not in the immediate +1h window.\n\n"
        "## Key Event-Window Moves\n\n"
        f"{_event_window_table_md(data)}\n\n"
        "## Timing And Gaps\n\n"
        f"{_lead_lag_table_md(data)}\n\n"
        f"{_gap_summary_table_md(data)}\n\n"
        "## Cautions\n\n"
        "- This is not a causal estimate of the debate effect.\n"
        "- Pratt overlaps separate campaign news later on May 6.\n"
        "- Volume conclusions are not supported by the current event table.\n"
        "- The current collection window ends on May 12.\n"
    )


def build_package_readme(data: PresentationPackageData) -> str:
    return (
        "# May 6 Debate Presentation Package\n\n"
        "This folder contains presentation-ready exports derived from "
        "`codex_docs/MAY_6_DEBATE_REPORT_2026-05-13.md` and the generated clean "
        "analysis artifacts.\n\n"
        "## Files\n\n"
        f"- `{HTML_NAME}`: browser and print-ready slide deck.\n"
        f"- `{DECK_MD_NAME}`: Markdown slide deck with `---` slide separators.\n"
        f"- `{NOTES_NAME}`: speaker notes keyed to the deck.\n"
        f"- `{BRIEF_NAME}`: one-page handout version.\n"
        f"- `{MANIFEST_NAME}`: source and output manifest.\n"
        f"- `assets/{ASSET_FIGURE_NAME}`: local copy of the debate figure.\n\n"
        "## Regenerate\n\n"
        "```bash\n"
        "python -m src.analysis.debate_report_package\n"
        "```\n\n"
        "The full project workflow also regenerates this package through "
        "`make analyze` and `make reproduce`.\n\n"
        "## Source Event\n\n"
        f"- Event ID: `{data.event_id}`\n"
        f"- Event: {data.event_name}\n"
        f"- Debate start: {_format_local_time(data.event_start_utc)}\n"
        f"- Source: {data.source_url}\n"
    )


def build_manifest(
    data: PresentationPackageData,
    written: dict[str, Path],
) -> dict[str, object]:
    return {
        "package_version": "2026-05-13",
        "event_id": data.event_id,
        "event_name": data.event_name,
        "event_start_utc": data.event_start_utc.isoformat(),
        "event_end_utc": data.event_end_utc.isoformat(),
        "candidates": list(data.candidates),
        "source_artifacts": {
            "report": data.report_path.as_posix(),
            "figure": data.figure_path.as_posix(),
            "events": data.events_path.as_posix(),
            "event_windows": data.event_windows_path.as_posix(),
            "lead_lag_summary": data.lead_lag_summary_path.as_posix(),
            "platform_gap_timeseries": data.platform_gap_timeseries_path.as_posix(),
        },
        "outputs": {key: path.as_posix() for key, path in sorted(written.items())},
    }


def _event_scope_table_md(data: PresentationPackageData) -> str:
    rows = [
        ("Event ID", f"`{data.event_id}`"),
        ("Local time", "Wednesday, May 6, 2026, 5:00-6:00 PM PDT"),
        ("UTC anchor", data.event_start_utc.isoformat()),
        ("Candidates", ", ".join(data.candidates)),
        ("Source", data.source_url),
    ]
    return _markdown_table(["Field", "Value"], rows)


def _event_scope_table_html(data: PresentationPackageData) -> str:
    rows = [
        ["Event ID", f"<code>{html.escape(data.event_id)}</code>"],
        ["Local time", "Wednesday, May 6, 2026, 5:00-6:00 PM PDT"],
        ["UTC anchor", html.escape(data.event_start_utc.isoformat())],
        ["Candidates", html.escape(", ".join(data.candidates))],
        ["Source", f"<a href=\"{html.escape(data.source_url)}\">NBC4</a>"],
    ]
    return _html_table(["Field", "Value"], rows, escape_cells=False)


def _event_window_table_md(data: PresentationPackageData) -> str:
    rows = []
    for candidate in data.candidates:
        candidate_rows = data.event_windows[data.event_windows["candidate"] == candidate]
        for platform in ("kalshi", "polymarket"):
            row = _platform_row(candidate_rows, platform)
            rows.append(
                (
                    candidate,
                    _platform_label(platform),
                    _percent(row.get("price_t0")),
                    _pp(row.get("price_change_1h")),
                    _pp(row.get("price_change_6h")),
                    _pp(row.get("price_change_24h")),
                    _pp(row.get("price_change_72h")),
                )
            )
    return _markdown_table(
        ["Candidate", "Platform", "Start", "+1h", "+6h", "+24h", "+72h"],
        rows,
    )


def _event_window_table_html(data: PresentationPackageData) -> str:
    rows = []
    for candidate in data.candidates:
        candidate_rows = data.event_windows[data.event_windows["candidate"] == candidate]
        for platform in ("kalshi", "polymarket"):
            row = _platform_row(candidate_rows, platform)
            rows.append(
                [
                    candidate,
                    _platform_label(platform),
                    _percent(row.get("price_t0")),
                    _pp(row.get("price_change_1h")),
                    _pp(row.get("price_change_6h")),
                    _pp(row.get("price_change_24h")),
                    _pp(row.get("price_change_72h")),
                ]
            )
    return _html_table(
        ["Candidate", "Platform", "Start", "+1h", "+6h", "+24h", "+72h"],
        rows,
        numeric_columns={2, 3, 4, 5, 6},
    )


def _lead_lag_table_md(data: PresentationPackageData) -> str:
    rows = []
    for candidate in data.candidates:
        row = _lead_row(data, candidate)
        rows.append(
            (
                candidate,
                str(row.get("conclusion", "n/a")),
                _minutes(row.get("best_lag_minutes")),
                _decimal(row.get("best_correlation"), digits=4),
                _p_value(row.get("regression_p_value")),
            )
        )
    return _markdown_table(
        ["Candidate", "Conclusion", "Best lag", "Best corr.", "Reg. p-value"],
        rows,
    )


def _lead_lag_table_html(data: PresentationPackageData) -> str:
    rows = []
    for candidate in data.candidates:
        row = _lead_row(data, candidate)
        rows.append(
            [
                candidate,
                str(row.get("conclusion", "n/a")),
                _minutes(row.get("best_lag_minutes")),
                _decimal(row.get("best_correlation"), digits=4),
                _p_value(row.get("regression_p_value")),
            ]
        )
    return _html_table(
        ["Candidate", "Conclusion", "Best lag", "Best corr.", "Reg. p-value"],
        rows,
        numeric_columns={2, 3, 4},
    )


def _gap_summary_table_md(data: PresentationPackageData) -> str:
    rows = []
    for candidate in data.candidates:
        row = _gap_row(data, candidate)
        rows.append(
            (
                candidate,
                _pp(row.get("mean_gap")),
                _pp(row.get("mean_abs_gap"), signed=False),
                _pp(row.get("max_abs_gap"), signed=False),
                _pp(row.get("first_gap")),
                _pp(row.get("last_gap")),
            )
        )
    return _markdown_table(
        ["Candidate", "Mean gap", "Mean abs.", "Max abs.", "First", "Last"],
        rows,
    )


def _gap_summary_table_html(data: PresentationPackageData) -> str:
    rows = []
    for candidate in data.candidates:
        row = _gap_row(data, candidate)
        rows.append(
            [
                candidate,
                _pp(row.get("mean_gap")),
                _pp(row.get("mean_abs_gap"), signed=False),
                _pp(row.get("max_abs_gap"), signed=False),
                _pp(row.get("first_gap")),
                _pp(row.get("last_gap")),
            ]
        )
    return _html_table(
        ["Candidate", "Mean gap", "Mean abs.", "Max abs.", "First", "Last"],
        rows,
        numeric_columns={1, 2, 3, 4, 5},
    )


def _select_event(events: pd.DataFrame, event_id: str) -> pd.Series:
    matches = events[events["event_id"] == event_id]
    if matches.empty:
        raise ValueError(f"Event not found: {event_id}")
    event = matches.iloc[0].copy()
    event["event_time_utc"] = pd.Timestamp(event["event_time_utc"])
    if event["event_time_utc"].tzinfo is None:
        event["event_time_utc"] = event["event_time_utc"].tz_localize("UTC")
    return event


def _platform_row(rows: pd.DataFrame, platform: str) -> dict[str, object]:
    matches = rows[rows["platform"] == platform]
    if matches.empty:
        return {}
    return dict(matches.iloc[0])


def _lead_row(data: PresentationPackageData, candidate: str) -> dict[str, object]:
    matches = data.lead_lag_summary[data.lead_lag_summary["candidate"] == candidate]
    if matches.empty:
        return {}
    return dict(matches.iloc[0])


def _gap_row(data: PresentationPackageData, candidate: str) -> dict[str, object]:
    matches = data.debate_gap_summary[data.debate_gap_summary["candidate"] == candidate]
    if matches.empty:
        return {}
    return dict(matches.iloc[0])


def _lead_lag_sentence(row: dict[str, object]) -> str:
    conclusion = row.get("conclusion")
    lag = row.get("best_lag_minutes")
    corr = row.get("best_correlation")
    if pd.isna(conclusion) or conclusion is None:
        return "Lead-lag: no available summary row."
    if pd.isna(lag):
        return f"Lead-lag: {conclusion}."
    return (
        f"Lead-lag: {conclusion}, best lag {_minutes(lag)}, "
        f"correlation {_decimal(corr, digits=4)}."
    )


def _gap_sentence(row: dict[str, object]) -> str:
    if not row:
        return "Platform gap: no debate-window gap summary available."
    return (
        "Debate-window gap: mean Kalshi-minus-Polymarket "
        f"{_pp(row.get('mean_gap'))}; mean absolute gap "
        f"{_pp(row.get('mean_abs_gap'), signed=False)}."
    )


def _format_local_time(timestamp: pd.Timestamp) -> str:
    local = pd.Timestamp(timestamp).tz_convert(LOCAL_TIMEZONE)
    return local.strftime("%A, %B %-d, %Y, %-I:%M %p %Z")


def _format_local_date(timestamp: pd.Timestamp) -> str:
    local = pd.Timestamp(timestamp).tz_convert(LOCAL_TIMEZONE)
    return local.strftime("%A, %B %-d, %Y")


def _platform_label(platform: str) -> str:
    return {"kalshi": "Kalshi", "polymarket": "Polymarket"}.get(platform, platform)


def _percent(value: object) -> str:
    if _is_missing(value):
        return "n/a"
    return f"{float(value) * 100:.1f}%"


def _pp(value: object, *, signed: bool = True) -> str:
    if _is_missing(value):
        return "n/a"
    if abs(float(value)) < 0.0000005:
        return "0.0 pp"
    sign = "+" if signed else ""
    return f"{float(value) * 100:{sign}.1f} pp"


def _minutes(value: object) -> str:
    if _is_missing(value):
        return "n/a"
    return f"{int(value)}m"


def _decimal(value: object, *, digits: int) -> str:
    if _is_missing(value):
        return "n/a"
    return f"{float(value):.{digits}f}"


def _p_value(value: object) -> str:
    if _is_missing(value):
        return "n/a"
    return f"{float(value):.2e}"


def _is_missing(value: object) -> bool:
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _markdown_table(headers: list[str], rows: list[tuple[object, ...]]) -> str:
    header = "| " + " | ".join(headers) + " |"
    divider = "| " + " | ".join("---" for _ in headers) + " |"
    body = [
        "| " + " | ".join(str(cell) for cell in row) + " |"
        for row in rows
    ]
    return "\n".join([header, divider, *body])


def _html_table(
    headers: list[str],
    rows: list[list[object]],
    *,
    numeric_columns: set[int] | None = None,
    escape_cells: bool = True,
) -> str:
    numeric_columns = numeric_columns or set()
    head = "".join(
        f"<th class=\"{'num' if index in numeric_columns else ''}\">{html.escape(header)}</th>"
        for index, header in enumerate(headers)
    )
    body_rows = []
    for row in rows:
        cells = []
        for index, cell in enumerate(row):
            text = str(cell)
            rendered = html.escape(text) if escape_cells else text
            css_class = " class=\"num\"" if index in numeric_columns else ""
            cells.append(f"<td{css_class}>{rendered}</td>")
        body_rows.append("<tr>" + "".join(cells) + "</tr>")
    return f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(body_rows)}</tbody></table>"


def _bullets_md(items: list[str]) -> str:
    return "\n".join(f"- {item}" for item in items)


def _bullets_html(items: list[str]) -> str:
    return "<ul>" + "".join(f"<li>{html.escape(item)}</li>" for item in items) + "</ul>"


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    args = build_parser().parse_args(argv)
    data = load_presentation_package_data(
        events_path=Path(args.events_path),
        event_windows_path=Path(args.event_windows_path),
        lead_lag_summary_path=Path(args.lead_lag_summary_path),
        platform_gap_timeseries_path=Path(args.platform_gap_timeseries_path),
        figure_path=Path(args.figure_path),
        report_path=Path(args.report_path),
        event_id=args.event_id,
        candidates=tuple(args.candidates or DEFAULT_CANDIDATES),
    )
    written = export_presentation_package(data, Path(args.output_dir))
    LOGGER.info("Wrote May 6 presentation package to %s", Path(args.output_dir))
    for path in written.values():
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
