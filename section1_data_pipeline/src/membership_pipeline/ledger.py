"""Content-addressed ledger of already-processed input files.

Keyed by SHA-256 checksum (not filename), so identical content re-dropped
under a new name is still recognised, while a file with the same name but
different content is correctly treated as new.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# One parsed ledger line. Deliberately not a TypedDict: these come from a JSON
# file that may have been hand-edited or truncated, so the reader must tolerate
# missing and unexpected keys rather than assume a shape it cannot enforce.
LedgerRecord = dict[str, Any]

# 1 MiB: large enough to be efficient, small enough not to slurp the whole file.
_CHUNK_SIZE = 1024 * 1024


def file_checksum(path: Path) -> str:
    """SHA-256 hex digest of `path`'s bytes, read in fixed-size chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_ledger(path: Path) -> dict[str, LedgerRecord]:
    """Read a JSONL ledger into `{checksum: record}`, first record wins per checksum.

    A missing file is the normal first-run state and yields `{}`. A line that
    is not valid JSON, or is valid JSON without a `checksum` field, is not
    usable as a ledger entry -- it is skipped with a warning naming the line
    number rather than crashing the batch.

    First-wins, not last-wins: whichever batch first processed a given checksum
    keeps permanent ownership of it. A later line for the same checksum -- e.g.
    an `--ignore-ledger` recovery run reprocessing the same content under a
    different batch id -- must not steal that ownership, or a subsequent
    genuine retry of the owning batch would be wrongly skipped as a duplicate.
    Such a repeat is logged as a warning naming both batch ids, so the
    condition is visible rather than silent.
    """
    if not path.is_file():
        return {}

    ledger: dict[str, LedgerRecord] = {}
    with path.open("r", encoding="utf-8") as handle:
        for line_number, raw_line in enumerate(handle, start=1):
            line = raw_line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                logger.warning(
                    "Ledger %s: line %d is not valid JSON, skipping", path, line_number
                )
                continue
            checksum = record.get("checksum") if isinstance(record, dict) else None
            if not checksum:
                logger.warning(
                    "Ledger %s: line %d has no checksum, skipping", path, line_number
                )
                continue
            if checksum in ledger:
                logger.warning(
                    "Ledger %s: line %d: checksum %s already owned by batch %r, "
                    "ignoring later record from batch %r",
                    path, line_number, checksum[:8],
                    ledger[checksum].get("batch_id"), record.get("batch_id"),
                )
                continue
            ledger[checksum] = record
    return ledger


def append_ledger(path: Path, *records: LedgerRecord) -> None:
    """Append JSON objects as lines, creating parent directories as needed.

    Variadic so a batch's records are written in one open/write/close rather than
    reopening the file per input file. That also narrows the window in which a
    crash can leave a batch half-recorded, though it does not close it -- a torn
    line is still possible, and `load_ledger` skips it with a warning rather than
    failing the next run.
    """
    if not records:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.writelines(json.dumps(record) + "\n" for record in records)
