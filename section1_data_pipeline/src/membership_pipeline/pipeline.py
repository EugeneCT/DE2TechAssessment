"""Batch orchestration: ingest, transform, validate, split, publish, archive."""

from __future__ import annotations

import logging
import shutil
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import polars as pl

from membership_pipeline.config import Config
from membership_pipeline.ingest import discover_input_files, read_applications
from membership_pipeline.ledger import (
    LedgerRecord,
    append_ledger,
    file_checksum,
    load_ledger,
)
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


class SuspectBatchError(ValueError):
    """A batch looks structurally wrong, not merely low-quality.

    Distinct from an ordinary rejection: individual bad rows are expected and
    are routed to the unsuccessful output. This is raised when the *shape* of
    the failures suggests the pipeline is misreading the feed.
    """


def check_dob_parse_rate(unparseable: int, total: int, max_rate: float) -> None:
    """Fail the batch if an implausible share of birthdays failed to parse.

    `transform.DOB_FORMATS` resolves the ambiguous `dd?dd?yyyy` families by
    separator: slash means month-first, dash means day-first. That convention is
    proven for the 1,495 supplied rows whose day exceeds 12 and *assumed* for the
    978 where both fields are 12 or under (A3 in /assumptions.md).

    If a future batch flips the convention, the assumption breaks in two ways at
    once. Rows with a day above 12 stop parsing -- loudly, but only into a
    rejection count nobody is watching. Rows where both fields are 12 or under
    parse *silently wrong*, minting a valid-looking membership ID from the wrong
    birthday. The second failure is undetectable per-row; the first is only
    detectable in aggregate. This check watches the first to catch the second.

    On the supplied data the unparseable rate is 0.0%; a flipped convention
    would put it near 30%. The default threshold of 10% sits far from both.
    """
    if total == 0 or unparseable == 0:
        return
    rate = unparseable / total
    if rate >= max_rate:
        raise SuspectBatchError(
            f"{unparseable} of {total} rows ({rate:.1%}) have an unparseable birthday, "
            f"at or above the {max_rate:.1%} threshold. This is the signature of the "
            f"feed changing its day/month convention (see A3 in assumptions.md): rows "
            f"with a day above 12 stop parsing, while rows with both fields under 13 "
            f"parse silently wrong. Nothing was published. Confirm the convention in "
            f"transform.DOB_FORMATS against the incoming files before rerunning; set "
            f"MAX_DOB_UNPARSEABLE_RATE higher only once the data is understood."
        )


@dataclass
class BatchResult:
    batch_id: str
    input_rows: int = 0
    successful_rows: int = 0
    unsuccessful_rows: int = 0
    source_files: list[str] = field(default_factory=list)
    skipped_files: list[str] = field(default_factory=list)
    successful_path: Path | None = None
    unsuccessful_path: Path | None = None


def atomic_write_csv(df: pl.DataFrame, path: Path) -> None:
    """Publish a CSV by rename so readers never observe a partial file.

    `write_csv` is not atomic, so buffering the frame in memory shrinks the
    partial-read window without closing it. The temp file sits in the *same*
    directory because the rename is only atomic within one filesystem, and is
    named `.<stem>.tmp` so a downstream `*.csv` glob cannot match it.
    `Path.replace` is `os.replace` underneath -- same atomic-rename guarantee.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.tmp"
    try:
        df.write_csv(tmp)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def hashed_filename(path: Path, checksum: str) -> str:
    """`<stem>.<checksum[:8]><suffix>`, e.g. `applications_dataset_1.a3f9c1d2.csv`.

    Identical content always yields the same destination name, so a retry
    harmlessly overwrites it; different content under the same original name
    yields a different name, so both copies survive side by side.
    """
    return f"{path.stem}.{checksum[:8]}{path.suffix}"


def archive_inputs(
    paths: Sequence[Path],
    checksums: Mapping[str, str],
    destination_dir: Path,
    batch_id: str,
) -> list[Path]:
    """Move consumed inputs into `<destination_dir>/<batch_id>/`, renamed by content hash.

    A move, never a delete: if anything downstream is wrong the batch can be
    replayed. Called last, so a mid-pipeline failure leaves inputs in place.
    Shared by both the archive (processed files) and duplicates (skipped
    files) folders -- same collision-proof naming scheme either way.
    """
    if not paths:
        return []
    destination = destination_dir / batch_id
    destination.mkdir(parents=True, exist_ok=True)
    moved = []
    for path in paths:
        name = hashed_filename(path, checksums[path.name])
        moved.append(Path(shutil.move(str(path), destination / name)))
    return moved


def _partition_by_ledger(
    inputs: Sequence[Path],
    checksums: Mapping[str, str],
    ledger: Mapping[str, LedgerRecord],
    batch_id: str,
) -> tuple[list[Path], list[Path]]:
    """Split `inputs` into (to_process, skipped) using the ledger skip rule.

    A file is a duplicate -- skipped -- only when its checksum is already in the
    ledger under a *different* batch id. The same batch id means this is a retry
    of the current batch, which must proceed so its outputs are overwritten, not
    silently dropped.
    """
    to_process: list[Path] = []
    skipped: list[Path] = []
    for path in inputs:
        record = ledger.get(checksums[path.name])
        if record is not None and record.get("batch_id") != batch_id:
            skipped.append(path)
            logger.info(
                "Batch %s: skipping %s as a duplicate of batch %s (checksum %s)",
                batch_id, path.name, record.get("batch_id"), checksums[path.name][:8],
            )
        else:
            to_process.append(path)
    return to_process, skipped


def run_batch(
    batch_id: str,
    config: Config,
    archive: bool = True,
    paths: Sequence[Path] | None = None,
    *,
    ignore_ledger: bool = False,
) -> BatchResult:
    """Process a batch of CSVs: `paths` if given, otherwise the drop folder as-is.

    A caller that already discovered the drop folder (the DAG) must pass that list
    verbatim so the folder is globbed exactly once per run -- otherwise a file that
    lands between discovery and this call would be processed here but missed by a
    caller still working off the stale discovery, and reprocessed next run.

    Every discovered file is checked against the already-processed ledger before
    ingest: a file whose content checksum is already recorded under a *different*
    batch id is a duplicate drop and is skipped (routed to `duplicates/` instead
    of `incoming/`), not published a second time. `ignore_ledger` bypasses this
    check entirely, for operational recovery -- and, because it is a recovery
    operation rebuilding outputs that were deleted, it also skips the ledger
    *write*, leaving the ledger exactly as it found it rather than recording
    this run's batch id as the owner of these checksums.
    """
    inputs = list(paths) if paths is not None else discover_input_files(config.incoming_dir)
    result = BatchResult(batch_id=batch_id, source_files=[p.name for p in inputs])

    if not inputs:
        logger.info("Batch %s: drop folder is empty, nothing to do", batch_id)
        return result

    # Computed once per file and reused for both the ledger skip-check below and
    # the hashed archive/duplicate filenames -- never hashed twice.
    checksums = {path.name: file_checksum(path) for path in inputs}

    to_process: list[Path]
    skipped: list[Path]
    if ignore_ledger:
        to_process, skipped = list(inputs), []
    else:
        ledger = load_ledger(config.ledger_path)
        to_process, skipped = _partition_by_ledger(inputs, checksums, ledger, batch_id)

    result.skipped_files = [p.name for p in skipped]

    if archive:
        archive_inputs(skipped, checksums, config.duplicates_dir, batch_id)

    if not to_process:
        logger.info("Batch %s: every discovered file was a duplicate, nothing to do", batch_id)
        return result

    raw = read_applications(to_process)
    result.input_rows = raw.height

    processed = add_rejection_reasons(
        add_derived_columns(raw), config.email_domain_policy
    )

    # Before anything is published: a batch whose birthdays largely failed to
    # parse is more likely to be misread than malformed. Raising here rather
    # than after the writes means a suspect batch publishes nothing at all, and
    # since archiving happens later the inputs stay in place for a clean replay.
    check_dob_parse_rate(
        unparseable=int(processed["dob_parsed"].is_null().sum()),
        total=processed.height,
        max_rate=config.max_dob_unparseable_rate,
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

    # `ignore_ledger` is an operational-recovery run (e.g. rebuilding outputs
    # that were deleted); it must leave the ledger exactly as it found it, so
    # the write is skipped along with the skip check above. Writing here under
    # a recovery batch id would let it steal checksum ownership from whichever
    # batch legitimately processed the file first, so a later genuine retry of
    # that batch would be wrongly skipped as a duplicate.
    if not ignore_ledger:
        # `.get(..., 0)` because a file that legitimately contributes zero data
        # rows (header-only CSV) has no group here -- it must record `rows: 0`,
        # not raise, since this runs after both outputs above are published.
        rows_per_file = {
            row["source_file"]: row["len"] for row in raw.group_by("source_file").len().to_dicts()
        }
        processed_at = datetime.now(UTC).isoformat()
        append_ledger(
            config.ledger_path,
            *(
                {
                    "checksum": checksums[path.name],
                    "filename": path.name,
                    "batch_id": batch_id,
                    "rows": rows_per_file.get(path.name, 0),
                    "processed_at": processed_at,
                }
                for path in to_process
            ),
        )

    if archive:
        archive_inputs(to_process, checksums, config.archive_dir, batch_id)

    logger.info(
        "Batch %s: %d rows in -> %d successful, %d unsuccessful (policy=%s)%s",
        batch_id, result.input_rows, result.successful_rows,
        result.unsuccessful_rows, config.email_domain_policy,
        f", {len(skipped)} duplicate file(s) skipped" if skipped else "",
    )
    return result
