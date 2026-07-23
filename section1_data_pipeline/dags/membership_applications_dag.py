"""Hourly orchestration of the membership application pipeline.

Only orchestration lives here. All processing logic is in the membership_pipeline
package so it stays unit-testable without an Airflow runtime.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pendulum
from airflow.decorators import dag, task

from membership_pipeline.config import load_config
from membership_pipeline.ingest import discover_input_files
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
    def discover(data_interval_start=None) -> dict:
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
    def process(batch: dict) -> dict:
        """Transform, validate and publish. Archiving is deliberately excluded.

        Reprocesses exactly the files `discover` saw -- not a fresh glob -- so a
        file landing after `discover` snapshotted the folder is left alone for the
        next run instead of being processed now and archived never.
        """
        config = load_config()
        paths = [Path(f) for f in batch["files"]]
        result = run_batch(batch["batch_id"], config, archive=False, paths=paths)
        return {
            "batch_id": result.batch_id,
            "input_rows": result.input_rows,
            "successful_rows": result.successful_rows,
            "unsuccessful_rows": result.unsuccessful_rows,
            "files": batch["files"],
        }

    @task
    def reconcile(summary: dict) -> dict:
        """Fail the run if any row went missing between input and outputs."""
        total = summary["successful_rows"] + summary["unsuccessful_rows"]
        if total != summary["input_rows"]:
            raise ValueError(
                f"Row count mismatch in batch {summary['batch_id']}: "
                f"{summary['input_rows']} in but {total} written"
            )
        return summary

    @task
    def archive(summary: dict) -> list[str]:
        """The commit point: only reached once outputs are written and reconciled."""
        config = load_config()
        expected = [Path(f) for f in summary["files"]]
        paths = [p for p in expected if p.exists()]
        for missing in set(expected) - set(paths):
            logger.warning(
                "Batch %s: expected input %s was not found at archive time; "
                "its data was already published but it will not be archived",
                summary["batch_id"], missing,
            )
        moved = archive_inputs(paths, config.archive_dir, summary["batch_id"])
        return [str(p) for p in moved]

    archive(reconcile(process(discover())))


membership_applications()
