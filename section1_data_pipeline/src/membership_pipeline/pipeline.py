"""Batch orchestration: ingest, transform, validate, split, publish, archive."""

from __future__ import annotations

import os
import shutil
from collections.abc import Sequence
from pathlib import Path

import polars as pl


def atomic_write_csv(df: pl.DataFrame, path: Path) -> None:
    """Publish a CSV by rename so readers never observe a partial file.

    `write_csv` is not atomic, so buffering the frame in memory shrinks the
    partial-read window without closing it. The temp file sits in the *same*
    directory because `os.replace` is only atomic within one filesystem, and is
    named `.<stem>.tmp` so a downstream `*.csv` glob cannot match it.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.tmp"
    try:
        df.write_csv(tmp)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def archive_inputs(paths: Sequence[Path], archive_dir: Path, batch_id: str) -> list[Path]:
    """Move consumed inputs into `archive/<batch_id>/`.

    A move, never a delete: if anything downstream is wrong the batch can be
    replayed. Called last, so a mid-pipeline failure leaves inputs in place.
    """
    destination = archive_dir / batch_id
    destination.mkdir(parents=True, exist_ok=True)
    return [Path(shutil.move(str(path), destination / path.name)) for path in paths]
