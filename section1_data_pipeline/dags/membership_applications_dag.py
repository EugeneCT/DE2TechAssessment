"""Hourly orchestration of the membership application pipeline.

Only orchestration lives here. All processing logic is in the membership_pipeline
package so it stays unit-testable without an Airflow runtime.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pendulum
from airflow.decorators import dag, task

from membership_pipeline.config import load_config
from membership_pipeline.ingest import discover_input_files
from membership_pipeline.ledger import file_checksum
from membership_pipeline.pipeline import archive_inputs, run_batch

logger = logging.getLogger(__name__)


@dag(
    dag_id="membership_applications",
    schedule="@hourly",
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    catchup=False,
    # One run at a time: two concurrent runs would race the same drop folder.
    max_active_runs=1,
    tags=["section1", "membership"],
)
def membership_applications():

    @task
    def discover(data_interval_start: Any = None) -> dict[str, Any]:
        """Snapshot the drop folder and derive a deterministic batch id.

        The id comes from the logical date, so a retry reuses it and overwrites
        its outputs instead of appending a duplicate batch.
        """
        config = load_config()
        files = discover_input_files(config.incoming_dir)
        return {
            "batch_id": data_interval_start.strftime("%Y%m%dT%H%M"),
            "files": [str(p) for p in files],
        }

    @task
    def process(batch: dict[str, Any]) -> dict[str, Any]:
        """Transform, validate and publish. Archiving is deliberately excluded.

        Reprocesses exactly the files `discover` saw -- not a fresh glob -- so a
        file landing after `discover` snapshotted the folder is left alone for the
        next run instead of being processed now and archived never.

        `run_batch` also applies the already-processed ledger check here, so a
        file that is a duplicate of an earlier batch contributes no rows even
        though archiving itself waits for the `archive` task below.
        """
        config = load_config()
        paths = [Path(f) for f in batch["files"]]
        result = run_batch(batch["batch_id"], config, archive=False, paths=paths)
        skipped_names = set(result.skipped_files)
        return {
            "batch_id": result.batch_id,
            "input_rows": result.input_rows,
            "successful_rows": result.successful_rows,
            "unsuccessful_rows": result.unsuccessful_rows,
            "files": batch["files"],
            # Split by the same names `run_batch` just partitioned internally, so
            # `archive` routes each file without re-deriving duplicate status.
            "processed_files": [f for f in batch["files"] if Path(f).name not in skipped_names],
            "skipped_files": [f for f in batch["files"] if Path(f).name in skipped_names],
        }

    @task
    def reconcile(summary: dict[str, Any]) -> dict[str, Any]:
        """Fail the run if any row went missing between input and outputs."""
        total = summary["successful_rows"] + summary["unsuccessful_rows"]
        if total != summary["input_rows"]:
            raise ValueError(
                f"Row count mismatch in batch {summary['batch_id']}: "
                f"{summary['input_rows']} in but {total} written"
            )
        return summary

    @task
    def archive(summary: dict[str, Any]) -> dict[str, Any]:
        """The commit point: only reached once outputs are written and reconciled.

        Processed files move to `archive/<batch-id>/`; files `process` skipped as
        duplicates move to `duplicates/<batch-id>/` instead, so the drop folder
        never accumulates them and an operator can see what was rejected and why.
        """
        config = load_config()

        def existing(paths: list[str]) -> list[Path]:
            candidates = [Path(p) for p in paths]
            found = [p for p in candidates if p.exists()]
            for missing in set(candidates) - set(found):
                logger.warning(
                    "Batch %s: expected input %s was not found at archive time; "
                    "its data was already published but it will not be archived",
                    summary["batch_id"], missing,
                )
            return found

        processed = existing(summary["processed_files"])
        skipped = existing(summary["skipped_files"])
        # Recomputed here rather than threaded through XCom: this task runs as a
        # separate process from `process`, and hashing a handful of drop-folder
        # CSVs is cheap next to serialising checksums across the task boundary.
        checksums = {p.name: file_checksum(p) for p in (*processed, *skipped)}

        archived = archive_inputs(processed, checksums, config.archive_dir, summary["batch_id"])
        duplicated = archive_inputs(skipped, checksums, config.duplicates_dir, summary["batch_id"])
        return {
            "archived": [str(p) for p in archived],
            "duplicates": [str(p) for p in duplicated],
        }

    archive(reconcile(process(discover())))


membership_applications()
