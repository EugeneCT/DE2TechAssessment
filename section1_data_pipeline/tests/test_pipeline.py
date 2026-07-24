from pathlib import Path

import polars as pl

from membership_pipeline.config import Config
from membership_pipeline.ledger import file_checksum, load_ledger
from membership_pipeline.pipeline import (
    FAILURE_COLUMNS,
    SUCCESS_COLUMNS,
    atomic_write_csv,
    hashed_filename,
    run_batch,
)

BATCH = "20260723T1000"


def read_output(path: Path | None) -> pl.DataFrame:
    """Read a published batch output.

    `BatchResult`'s output paths are `Path | None` because a batch that finds
    nothing to process publishes nothing. Every caller here has just run a
    non-empty batch, so the assert states that precondition once instead of
    each call site silently assuming it.
    """
    assert path is not None, "a non-empty batch must publish both output files"
    return pl.read_csv(path)


def write_applications_csv(path, *rows):
    header = "name,email,date_of_birth,mobile_no\n"
    path.write_text(header + "".join(row + "\n" for row in rows), encoding="utf-8")
    return path


def test_atomic_write_leaves_no_temp_file(tmp_path):
    target = tmp_path / "out.csv"
    atomic_write_csv(pl.DataFrame({"a": [1]}), target)
    assert target.exists()
    assert list(tmp_path.iterdir()) == [target]


def test_atomic_write_overwrites_an_existing_file(tmp_path):
    target = tmp_path / "out.csv"
    atomic_write_csv(pl.DataFrame({"a": [1]}), target)
    atomic_write_csv(pl.DataFrame({"a": [2]}), target)
    assert pl.read_csv(target)["a"].to_list() == [2]


def test_end_to_end_split_matches_the_baseline(real_datasets, config):
    result = run_batch(BATCH, config)
    assert result.input_rows == 4999
    assert result.successful_rows == 706
    assert result.unsuccessful_rows == 4293


def test_every_input_row_is_accounted_for(real_datasets, config):
    result = run_batch(BATCH, config)
    assert result.successful_rows + result.unsuccessful_rows == result.input_rows


def test_output_columns_match_the_contract(real_datasets, config):
    result = run_batch(BATCH, config)
    assert tuple(read_output(result.successful_path).columns) == SUCCESS_COLUMNS
    assert tuple(read_output(result.unsuccessful_path).columns) == FAILURE_COLUMNS


def test_per_rule_failure_counts_match_the_baseline(real_datasets, config):
    result = run_batch(BATCH, config)
    reasons = read_output(result.unsuccessful_path)["rejection_reasons"]
    counts = {
        code: reasons.str.contains(code).sum()
        for code in ("mobile_not_8_digits", "not_above_18", "email_domain_not_allowed")
    }
    assert counts == {
        "mobile_not_8_digits": 3758,
        "not_above_18": 1063,
        "email_domain_not_allowed": 1476,
    }


def test_known_membership_id_appears_in_the_successful_output(real_datasets, config):
    result = run_batch(BATCH, config)
    ids = read_output(result.successful_path)["membership_id"].to_list()
    assert ids.count("Williamson_2b72a") == 2, "the documented ID collision"


def test_inputs_are_archived_under_the_batch_id(real_datasets, config):
    # Hashed names are content-derived, so compute the expected names from the
    # inputs before `run_batch` moves (and thereby renames) them.
    originals = [
        config.incoming_dir / "applications_dataset_1.csv",
        config.incoming_dir / "applications_dataset_2.csv",
    ]
    expected = sorted(hashed_filename(p, file_checksum(p)) for p in originals)

    run_batch(BATCH, config)
    assert list(config.incoming_dir.glob("*.csv")) == []
    archived = sorted(p.name for p in (config.archive_dir / BATCH).glob("*.csv"))
    assert archived == expected


def test_rerunning_the_same_batch_is_idempotent(real_datasets, config):
    first = run_batch(BATCH, config)
    first_archived = sorted(p.name for p in (config.archive_dir / BATCH).glob("*.csv"))

    # A retry re-reads the archived inputs; simulate by copying them back under
    # their original names (stripping the trailing `.<checksum[:8]>` segment),
    # so the retry is a genuine same-name, same-content replay.
    for path in (config.archive_dir / BATCH).glob("*.csv"):
        original_stem = path.stem.rsplit(".", 1)[0]
        path.rename(config.incoming_dir / f"{original_stem}{path.suffix}")
    second = run_batch(BATCH, config)

    assert second.successful_rows == first.successful_rows
    assert second.unsuccessful_rows == first.unsuccessful_rows
    assert second.skipped_files == [], (
        "a retry of the same batch id must never be treated as a duplicate"
    )
    assert len(list(config.successful_dir.glob("*.csv"))) == 1
    # Identical content re-archived under the same batch id hashes to the same
    # name, so the retry overwrites in place rather than accumulating a second
    # copy -- this is the actual proof of idempotency, not just the row counts.
    second_archived = sorted(p.name for p in (config.archive_dir / BATCH).glob("*.csv"))
    assert second_archived == first_archived


def test_explicit_paths_processes_only_those_files_and_ignores_the_rest(real_datasets, config):
    """`paths` is authoritative: a file present in the drop folder but not passed
    in must be neither processed nor archived -- the DAG relies on this so a file
    landing after discovery is left alone for the next run instead of being
    processed now and archived never."""
    only_first = [config.incoming_dir / "applications_dataset_1.csv"]
    result = run_batch(BATCH, config, paths=only_first)

    assert result.source_files == ["applications_dataset_1.csv"]
    assert result.input_rows == 1999
    untouched = config.incoming_dir / "applications_dataset_2.csv"
    assert untouched.exists(), "the file not passed in must be left in the drop folder"


def test_omitting_paths_still_globs_the_drop_folder(real_datasets, config):
    result = run_batch(BATCH, config)
    assert sorted(result.source_files) == [
        "applications_dataset_1.csv",
        "applications_dataset_2.csv",
    ]
    assert result.input_rows == 4999


def test_empty_drop_folder_is_a_no_op(config):
    result = run_batch(BATCH, config)
    assert result.input_rows == 0
    assert result.successful_path is None
    assert list(config.successful_dir.iterdir()) == []


def test_provider_allowlist_policy_yields_no_successful_applications(real_datasets, data_root):
    allowlist = Config(data_root=data_root, email_domain_policy="provider_allowlist")
    result = run_batch(BATCH, allowlist)
    assert result.successful_rows == 0


# --- Already-processed ledger (Gap A) and hashed archive names (Gap B) --------

VALID_ROW = "John Smith,john@example.com,2000-01-01,12345678"


def test_duplicate_content_dropped_in_a_later_batch_is_skipped_and_not_republished(config):
    write_applications_csv(config.incoming_dir / "a.csv", VALID_ROW)
    first = run_batch("BATCH1", config)
    assert first.successful_rows == 1

    # Same bytes, re-dropped under a new batch id.
    write_applications_csv(config.incoming_dir / "a.csv", VALID_ROW)
    second = run_batch("BATCH2", config)

    assert second.input_rows == 0
    assert second.successful_rows == 0
    assert second.skipped_files == ["a.csv"]
    assert second.successful_path is None
    assert not (config.successful_dir / "successful_BATCH2.csv").exists()

    # The member published in BATCH1 was not published a second time.
    total_successful_rows = sum(pl.read_csv(p).height for p in config.successful_dir.glob("*.csv"))
    assert total_successful_rows == 1

    # It was rejected visibly, not silently dropped: routed to duplicates/, and
    # the drop folder does not accumulate it.
    assert list(config.incoming_dir.glob("*.csv")) == []
    duplicate_files = list((config.duplicates_dir / "BATCH2").glob("*.csv"))
    assert len(duplicate_files) == 1
    assert duplicate_files[0].name.startswith("a.")


def test_identical_content_under_a_different_filename_is_still_skipped(config):
    write_applications_csv(config.incoming_dir / "a.csv", VALID_ROW)
    run_batch("BATCH1", config)

    # Same bytes as a.csv, dropped under a different name -- content-addressing
    # must catch this even though a filename-based check would miss it.
    write_applications_csv(config.incoming_dir / "b.csv", VALID_ROW)
    second = run_batch("BATCH2", config)

    assert second.skipped_files == ["b.csv"]
    assert second.input_rows == 0


def test_same_filename_different_content_both_survive_the_archive_under_distinct_names(config):
    write_applications_csv(config.incoming_dir / "a.csv", VALID_ROW)
    run_batch(BATCH, config)

    # Same batch id (a correction, not a retry) and same filename, but different
    # content -- both copies land in the same archive/<batch_id>/ directory, so
    # this is exactly the scenario an un-hashed archive name would silently lose.
    write_applications_csv(
        config.incoming_dir / "a.csv", "Jane Doe,jane@example.com,2000-01-01,87654321"
    )
    second = run_batch(BATCH, config)

    assert second.skipped_files == [], (
        "different content is never a duplicate, even under the same name"
    )
    assert second.successful_rows == 1

    archived_names = sorted(p.name for p in (config.archive_dir / BATCH).glob("*.csv"))
    assert len(archived_names) == 2
    assert len(set(archived_names)) == 2, "both versions must survive under distinct hashed names"


def test_ignore_ledger_bypasses_the_skip_check(config):
    write_applications_csv(config.incoming_dir / "a.csv", VALID_ROW)
    run_batch("BATCH1", config)

    write_applications_csv(config.incoming_dir / "a.csv", VALID_ROW)
    result = run_batch("BATCH2", config, ignore_ledger=True)

    assert result.skipped_files == []
    assert result.successful_rows == 1
    assert result.input_rows == 1


def test_all_files_skipped_is_treated_like_an_empty_batch(config):
    write_applications_csv(config.incoming_dir / "a.csv", VALID_ROW)
    run_batch("BATCH1", config)

    write_applications_csv(config.incoming_dir / "a.csv", VALID_ROW)
    result = run_batch("BATCH2", config)

    assert result.input_rows == 0
    assert result.successful_path is None
    assert result.unsuccessful_path is None
    assert list(config.successful_dir.glob("*BATCH2*")) == []
    assert list(config.unsuccessful_dir.glob("*BATCH2*")) == []


# --- Header-only CSV (a valid file contributing zero data rows) --------------


def test_header_only_csv_alongside_a_valid_csv_completes_the_batch(config):
    """A CSV with a header and no data rows is a legitimate zero-row input, not
    an error: the batch must complete, publish the valid applicant once, record
    the header-only file with rows: 0, archive both files, and empty incoming/."""
    write_applications_csv(config.incoming_dir / "empty.csv")  # header only
    write_applications_csv(config.incoming_dir / "a.csv", VALID_ROW)

    result = run_batch(BATCH, config)

    assert result.input_rows == 1
    assert result.successful_rows == 1
    assert list(config.incoming_dir.glob("*.csv")) == []

    archived = sorted(p.name for p in (config.archive_dir / BATCH).glob("*.csv"))
    assert len(archived) == 2

    records_by_filename = {r["filename"]: r for r in load_ledger(config.ledger_path).values()}
    assert records_by_filename["empty.csv"]["rows"] == 0
    assert records_by_filename["a.csv"]["rows"] == 1


def test_regression_header_only_csv_does_not_cause_duplicate_publication(config):
    """The reviewer-reported scenario: a header-only CSV alongside a valid CSV
    used to raise a KeyError after publishing but before the ledger append,
    leaving nothing recorded and letting the next batch republish the same
    applicant. Re-dropping the same files under a new batch id must now
    publish nothing."""
    write_applications_csv(config.incoming_dir / "empty.csv")
    write_applications_csv(config.incoming_dir / "a.csv", VALID_ROW)
    first = run_batch("BATCH1", config)
    assert first.successful_rows == 1

    write_applications_csv(config.incoming_dir / "empty.csv")
    write_applications_csv(config.incoming_dir / "a.csv", VALID_ROW)
    second = run_batch("BATCH2", config)

    assert second.successful_rows == 0
    assert second.successful_path is None
    total_successful_rows = sum(
        pl.read_csv(p).height for p in config.successful_dir.glob("*.csv")
    )
    assert total_successful_rows == 1, "the applicant must be published exactly once"


# --- --ignore-ledger must not poison checksum ownership -----------------------


def test_ignore_ledger_leaves_the_ledger_file_unchanged(config):
    write_applications_csv(config.incoming_dir / "a.csv", VALID_ROW)
    run_batch("BATCH1", config)
    before = config.ledger_path.read_bytes()

    write_applications_csv(config.incoming_dir / "a.csv", VALID_ROW)
    run_batch("BATCH2", config, ignore_ledger=True)

    assert config.ledger_path.read_bytes() == before


def test_retry_of_the_original_batch_is_not_skipped_after_an_ignore_ledger_run(config):
    """A recovery run under a different batch id must not steal checksum
    ownership: a later genuine retry of the batch that actually owns the
    checksum must still process, not be skipped as a duplicate of the
    recovery run."""
    write_applications_csv(config.incoming_dir / "a.csv", VALID_ROW)
    run_batch("BATCH1", config)

    write_applications_csv(config.incoming_dir / "a.csv", VALID_ROW)
    run_batch("BATCH2", config, ignore_ledger=True)

    write_applications_csv(config.incoming_dir / "a.csv", VALID_ROW)
    retry = run_batch("BATCH1", config)

    assert retry.skipped_files == []
    assert retry.successful_rows == 1
