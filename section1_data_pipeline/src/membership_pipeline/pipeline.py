"""Batch orchestration: ingest, transform, validate, split, publish, archive."""

from __future__ import annotations

import logging
import os
import shutil
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from membership_pipeline.config import Config
from membership_pipeline.ingest import discover_input_files, read_applications
from membership_pipeline.membership import membership_id_expr
from membership_pipeline.transform import add_derived_columns
from membership_pipeline.validate import add_rejection_reasons

logger = logging.getLogger(__name__)

SHARED_COLUMNS: tuple[str, ...] = (
    "first_name",
    "last_name",
    "date_of_birth",
    "email",
    "mobile_no",
    "above_18",
)
SUCCESS_COLUMNS: tuple[str, ...] = (*SHARED_COLUMNS, "membership_id")

# The unsuccessful file also carries the applicant's original, untransformed values.
# `add_derived_columns` overwrites date_of_birth and mobile_no in place, so without
# these a row rejected as dob_unparseable would show an empty date_of_birth and no
# trace of what the applicant actually typed -- exactly what a human diagnosing the
# rejection needs. Successful rows never need them.
FAILURE_COLUMNS: tuple[str, ...] = (
    *SHARED_COLUMNS,
    "raw_date_of_birth",
    "raw_mobile_no",
    "rejection_reasons",
)


@dataclass
class BatchResult:
    batch_id: str
    input_rows: int = 0
    successful_rows: int = 0
    unsuccessful_rows: int = 0
    source_files: list[str] = field(default_factory=list)
    successful_path: Path | None = None
    unsuccessful_path: Path | None = None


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


def run_batch(
    batch_id: str,
    config: Config,
    archive: bool = True,
    paths: Sequence[Path] | None = None,
) -> BatchResult:
    """Process a batch of CSVs: `paths` if given, otherwise the drop folder as-is.

    A caller that already discovered the drop folder (the DAG) must pass that list
    verbatim so the folder is globbed exactly once per run -- otherwise a file that
    lands between discovery and this call would be processed here but missed by a
    caller still working off the stale discovery, and reprocessed next run.
    """
    inputs = list(paths) if paths is not None else discover_input_files(config.incoming_dir)
    result = BatchResult(batch_id=batch_id, source_files=[p.name for p in inputs])

    if not inputs:
        logger.info("Batch %s: drop folder is empty, nothing to do", batch_id)
        return result

    raw = read_applications(inputs)
    result.input_rows = raw.height

    processed = add_rejection_reasons(
        add_derived_columns(raw), config.email_domain_policy
    )

    successful = processed.filter(pl.col("rejection_reasons") == "").with_columns(
        membership_id_expr().alias("membership_id")
    )
    unsuccessful = processed.filter(pl.col("rejection_reasons") != "")

    result.successful_rows = successful.height
    result.unsuccessful_rows = unsuccessful.height

    result.successful_path = config.successful_dir / f"successful_{batch_id}.csv"
    result.unsuccessful_path = config.unsuccessful_dir / f"unsuccessful_{batch_id}.csv"
    atomic_write_csv(successful.select(*SUCCESS_COLUMNS), result.successful_path)
    atomic_write_csv(unsuccessful.select(*FAILURE_COLUMNS), result.unsuccessful_path)

    if archive:
        archive_inputs(inputs, config.archive_dir, batch_id)

    logger.info(
        "Batch %s: %d rows in -> %d successful, %d unsuccessful (policy=%s)",
        batch_id, result.input_rows, result.successful_rows,
        result.unsuccessful_rows, config.email_domain_policy,
    )
    return result
