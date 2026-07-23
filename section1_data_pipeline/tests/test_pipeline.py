import polars as pl
import pytest

from membership_pipeline.config import Config
from membership_pipeline.pipeline import (
    FAILURE_COLUMNS,
    SUCCESS_COLUMNS,
    atomic_write_csv,
    run_batch,
)

BATCH = "20260723T1000"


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
    assert tuple(pl.read_csv(result.successful_path).columns) == SUCCESS_COLUMNS
    assert tuple(pl.read_csv(result.unsuccessful_path).columns) == FAILURE_COLUMNS


def test_per_rule_failure_counts_match_the_baseline(real_datasets, config):
    result = run_batch(BATCH, config)
    reasons = pl.read_csv(result.unsuccessful_path)["rejection_reasons"]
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
    ids = pl.read_csv(result.successful_path)["membership_id"].to_list()
    assert ids.count("Williamson_2b72a") == 2, "the documented ID collision"


def test_inputs_are_archived_under_the_batch_id(real_datasets, config):
    run_batch(BATCH, config)
    assert list(config.incoming_dir.glob("*.csv")) == []
    archived = sorted(p.name for p in (config.archive_dir / BATCH).glob("*.csv"))
    assert archived == ["applications_dataset_1.csv", "applications_dataset_2.csv"]


def test_rerunning_the_same_batch_is_idempotent(real_datasets, config):
    first = run_batch(BATCH, config)
    # A retry re-reads the archived inputs; simulate by copying them back.
    for path in (config.archive_dir / BATCH).glob("*.csv"):
        path.rename(config.incoming_dir / path.name)
    second = run_batch(BATCH, config)

    assert second.successful_rows == first.successful_rows
    assert second.unsuccessful_rows == first.unsuccessful_rows
    assert len(list(config.successful_dir.glob("*.csv"))) == 1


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


def test_literal_policy_yields_no_successful_applications(real_datasets, data_root):
    """Demonstrates why the brief's literal wording is not the default."""
    literal = Config(data_root=data_root, email_domain_policy="literal")
    result = run_batch(BATCH, literal)
    assert result.successful_rows == 0
    assert result.unsuccessful_rows == 4999


def test_provider_allowlist_policy_yields_no_successful_applications(real_datasets, data_root):
    allowlist = Config(data_root=data_root, email_domain_policy="provider_allowlist")
    result = run_batch(BATCH, allowlist)
    assert result.successful_rows == 0
