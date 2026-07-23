"""Run one batch from the command line: `python -m membership_pipeline`."""

from __future__ import annotations

import argparse
import logging
from datetime import UTC, datetime

from membership_pipeline.config import load_config
from membership_pipeline.pipeline import run_batch


def main() -> int:
    parser = argparse.ArgumentParser(description="Process one membership application batch.")
    parser.add_argument(
        "--batch-id",
        default=datetime.now(UTC).strftime("%Y%m%dT%H00"),
        help="Batch identifier; defaults to the current UTC hour.",
    )
    parser.add_argument(
        "--no-archive",
        action="store_true",
        help="Leave consumed inputs in the drop folder (useful for repeated local runs).",
    )
    parser.add_argument(
        "--ignore-ledger",
        action="store_true",
        help=(
            "Bypass the already-processed skip check and process every discovered "
            "file regardless of ledger state, without recording this run in the "
            "ledger either -- the ledger is left exactly as it found it. For "
            "operational recovery only (e.g. outputs were deleted and must be "
            "rebuilt) -- normal runs should not need this, since a genuine retry "
            "of the same batch id is never skipped."
        ),
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    config = load_config()
    result = run_batch(
        args.batch_id, config, archive=not args.no_archive, ignore_ledger=args.ignore_ledger
    )

    print(
        f"batch={result.batch_id} in={result.input_rows} "
        f"successful={result.successful_rows} unsuccessful={result.unsuccessful_rows} "
        f"skipped={len(result.skipped_files)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
