"""File I/O helpers for raw archives and clean Parquet outputs."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from pathlib import Path
import gzip
import glob
import json
import os
import tempfile
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq


JsonRecord = dict[str, Any]


def _open_text(path: Path, mode: str):
    if path.suffix == ".gz":
        return gzip.open(path, mode, encoding="utf-8")
    return path.open(mode, encoding="utf-8")


def write_jsonl_records(
    path: Path | str,
    records: Iterable[JsonRecord],
    *,
    append: bool = True,
    allow_overwrite: bool = False,
) -> int:
    """Write JSONL or JSONL.GZ records.

    Append mode is the default for raw archives. Non-append writes refuse to
    overwrite existing files unless ``allow_overwrite`` is explicitly set.
    """

    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if not append and output_path.exists() and not allow_overwrite:
        raise FileExistsError(f"Refusing to overwrite existing archive: {output_path}")

    mode = "at" if append else "wt"
    count = 0
    with _open_text(output_path, mode) as file:
        for record in records:
            file.write(json.dumps(record, sort_keys=True, separators=(",", ":")))
            file.write("\n")
            count += 1
    return count


def iter_jsonl_records(path: Path | str) -> Iterator[JsonRecord]:
    """Yield JSON records from a JSONL or JSONL.GZ file."""

    input_path = Path(path)
    with _open_text(input_path, "rt") as file:
        for line_number, line in enumerate(file, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                payload = json.loads(stripped)
            except json.JSONDecodeError as error:
                raise ValueError(
                    f"Invalid JSON in {input_path} at line {line_number}"
                ) from error
            if not isinstance(payload, dict):
                raise ValueError(
                    f"Expected object record in {input_path} at line {line_number}"
                )
            yield payload


def iter_jsonl_paths(patterns: Path | str | Iterable[Path | str]) -> Iterator[Path]:
    """Yield matching JSONL paths in deterministic order."""

    if isinstance(patterns, str | Path):
        pattern_list: Iterable[Path | str] = (patterns,)
    else:
        pattern_list = patterns

    seen: set[Path] = set()
    for pattern in pattern_list:
        pattern_text = str(pattern)
        if any(character in pattern_text for character in "*?[]"):
            matches = [Path(match) for match in glob.glob(pattern_text, recursive=True)]
        else:
            path = Path(pattern)
            matches = [path] if path.exists() else []

        for path in sorted(matches):
            resolved = path.resolve()
            if resolved in seen or not path.is_file():
                continue
            seen.add(resolved)
            yield path


def read_jsonl_records(patterns: Path | str | Iterable[Path | str]) -> list[JsonRecord]:
    """Read records from one or more JSONL/JSONL.GZ files matched by path or glob."""

    records: list[JsonRecord] = []
    for path in iter_jsonl_paths(patterns):
        records.extend(iter_jsonl_records(path))
    return records


def write_parquet_atomic(
    table_or_frame: pa.Table | pd.DataFrame,
    path: Path | str,
    *,
    schema: pa.Schema | None = None,
) -> Path:
    """Write a Parquet file through a same-directory temporary file."""

    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if isinstance(table_or_frame, pd.DataFrame):
        table = pa.Table.from_pandas(table_or_frame, schema=schema, preserve_index=False)
    else:
        table = table_or_frame.cast(schema) if schema is not None else table_or_frame

    temp_file = tempfile.NamedTemporaryFile(
        dir=output_path.parent,
        prefix=f".{output_path.name}.",
        suffix=".tmp",
        delete=False,
    )
    temp_path = Path(temp_file.name)
    temp_file.close()

    try:
        pq.write_table(table, temp_path)
        os.replace(temp_path, output_path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise

    return output_path
