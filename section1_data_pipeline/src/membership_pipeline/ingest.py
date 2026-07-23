"""Discovery and typed reading of the hourly application drop folder."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import polars as pl

RAW_COLUMNS: tuple[str, ...] = ("name", "email", "date_of_birth", "mobile_no")

_EMPTY_SCHEMA = {column: pl.String for column in (*RAW_COLUMNS, "source_file")}


def discover_input_files(incoming_dir: Path) -> list[Path]:
    """Every CSV currently in the drop folder, sorted for deterministic batches.

    The brief says a varying number of datasets arrive each hour, so files are
    globbed rather than named. Partially written files use a `.tmp` suffix
    (e.g. `.partial.csv.tmp`), so the `*.csv` glob excludes them -- a leading
    dot alone would not, since `Path.glob("*.csv")` matches dotfiles too.
    """
    if not incoming_dir.is_dir():
        return []
    return sorted(p for p in incoming_dir.glob("*.csv") if p.is_file())


def read_applications(paths: Sequence[Path]) -> pl.DataFrame:
    """Read and concatenate application CSVs, tagging each row with its source.

    `infer_schema_length=0` forces every column to String. Without it polars reads
    `mobile_no` as an integer, which discards leading zeros and fails outright on
    the 304 values containing a space.
    """
    if not paths:
        return pl.DataFrame(schema=_EMPTY_SCHEMA)

    frames = []
    for path in paths:
        frame = pl.read_csv(path, infer_schema_length=0)
        missing = set(RAW_COLUMNS) - set(frame.columns)
        if missing:
            raise ValueError(
                f"{path.name} is missing required columns: {sorted(missing)}"
            )
        frames.append(
            frame.select(*RAW_COLUMNS).with_columns(
                pl.lit(path.name).alias("source_file")
            )
        )
    return pl.concat(frames, how="vertical")
