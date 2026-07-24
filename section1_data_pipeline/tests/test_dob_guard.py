"""The batch-level guard against a changed day/month convention.

`transform.DOB_FORMATS` reads the separator as the day/month signal. That is
proven for the supplied rows whose day exceeds 12 and assumed for the rest, so
a feed that flips convention would corrupt some rows silently. The unit that
can detect it is the batch, not the row -- these tests cover that guard.
"""

import pytest

from membership_pipeline.config import Config
from membership_pipeline.pipeline import (
    SuspectBatchError,
    check_dob_parse_rate,
    run_batch,
)
from tests.conftest import read_output

BATCH = "20260723T1000"


def test_no_unparseable_rows_passes():
    check_dob_parse_rate(unparseable=0, total=1000, max_rate=0.10)


def test_empty_batch_passes():
    """0/0 must not raise, and must not divide by zero."""
    check_dob_parse_rate(unparseable=0, total=0, max_rate=0.10)


def test_a_few_bad_birthdays_are_tolerated():
    """Individual malformed values are ordinary -- they become rejected rows."""
    check_dob_parse_rate(unparseable=9, total=1000, max_rate=0.10)


def test_at_the_threshold_it_fails():
    with pytest.raises(SuspectBatchError):
        check_dob_parse_rate(unparseable=100, total=1000, max_rate=0.10)


def test_well_over_the_threshold_it_fails():
    with pytest.raises(SuspectBatchError, match="unparseable birthday"):
        check_dob_parse_rate(unparseable=300, total=1000, max_rate=0.10)


def test_the_error_names_the_numbers_and_the_cause():
    """An operator reading this at 3am needs the counts and the likely reason."""
    with pytest.raises(SuspectBatchError) as excinfo:
        check_dob_parse_rate(unparseable=300, total=1000, max_rate=0.10)

    message = str(excinfo.value)
    assert "300 of 1000" in message
    assert "30.0%" in message
    assert "day/month convention" in message
    assert "Nothing was published" in message


def test_threshold_of_one_disables_the_guard():
    """max_rate=1.0 tolerates everything short of a total failure, for a feed
    that is legitimately this dirty."""
    check_dob_parse_rate(unparseable=999, total=1000, max_rate=1.0)


# --- end to end ---------------------------------------------------------------

# Both fields are 12 or under, so these parse under either convention -- which is
# exactly why a flipped convention corrupts them silently instead of failing.
AMBIGUOUS_ROWS = [
    "John Smith,john@example.com,03-04-1990,12345678",
    "Jane Doe,jane@example.com,05-06-1991,12345679",
]

# Day above 12, so these cannot be read as a month: under the current dash =>
# day-first rule they parse, and under a flipped rule they would not.
UNAMBIGUOUS_ROWS = [
    f"P{i} Q{i},p{i}@example.com,{13 + i}-04-1990,1234567{i % 10}" for i in range(8)
]


def write_batch(config, rows):
    path = config.incoming_dir / "a.csv"
    header = "name,email,date_of_birth,mobile_no\n"
    path.write_text(header + "".join(r + "\n" for r in rows), encoding="utf-8")
    return path


def test_a_normal_batch_is_unaffected(config):
    write_batch(config, AMBIGUOUS_ROWS + UNAMBIGUOUS_ROWS)
    result = run_batch(BATCH, config)
    assert result.input_rows == 10
    assert result.successful_rows == 10


def test_a_batch_that_flipped_convention_fails_and_publishes_nothing(data_root):
    """The scenario the guard exists for: every dash-separated date now carries
    a month first, so the day-above-12 rows stop parsing."""
    config = Config(data_root=data_root, email_domain_policy="tld")
    # Written as MM-DD-YYYY. Under the pipeline's dash => day-first rule the
    # month lands in the day position, and 13..20 is not a valid day.
    flipped = [
        f"P{i} Q{i},p{i}@example.com,04-{13 + i}-1990,1234567{i % 10}" for i in range(8)
    ]
    write_batch(config, flipped + AMBIGUOUS_ROWS)

    with pytest.raises(SuspectBatchError, match="day/month convention"):
        run_batch(BATCH, config)

    assert list(config.successful_dir.glob("*.csv")) == []
    assert list(config.unsuccessful_dir.glob("*.csv")) == []


def test_a_suspect_batch_leaves_its_inputs_in_place_for_replay(data_root):
    """Archiving happens after publication, so a raise here must not consume
    the inputs -- the batch has to be replayable once the parser is corrected."""
    config = Config(data_root=data_root, email_domain_policy="tld")
    flipped = [
        f"P{i} Q{i},p{i}@example.com,04-{13 + i}-1990,1234567{i % 10}" for i in range(8)
    ]
    source = write_batch(config, flipped + AMBIGUOUS_ROWS)

    with pytest.raises(SuspectBatchError):
        run_batch(BATCH, config)

    assert source.exists(), "a suspect batch must not consume its own inputs"
    assert list(config.archive_dir.glob("**/*.csv")) == []


def test_a_suspect_batch_is_not_recorded_in_the_ledger(data_root):
    """Otherwise the replay after fixing the parser would be skipped as a
    duplicate of the run that failed."""
    config = Config(data_root=data_root, email_domain_policy="tld")
    flipped = [
        f"P{i} Q{i},p{i}@example.com,04-{13 + i}-1990,1234567{i % 10}" for i in range(8)
    ]
    write_batch(config, flipped + AMBIGUOUS_ROWS)

    with pytest.raises(SuspectBatchError):
        run_batch(BATCH, config)

    assert not config.ledger_path.exists()


def test_the_threshold_is_configurable_per_batch(data_root):
    """A feed known to be this dirty can raise the bar rather than lose the gate."""
    tolerant = Config(
        data_root=data_root, email_domain_policy="tld", max_dob_unparseable_rate=0.95
    )
    flipped = [
        f"P{i} Q{i},p{i}@example.com,04-{13 + i}-1990,1234567{i % 10}" for i in range(8)
    ]
    write_batch(tolerant, flipped + AMBIGUOUS_ROWS)

    result = run_batch(BATCH, tolerant)
    assert result.input_rows == 10
    # The 8 flipped rows are still rejected -- individually, as bad birthdays.
    assert result.unsuccessful_rows == 8
    reasons = read_output(result.unsuccessful_path)["rejection_reasons"]
    assert reasons.str.contains("dob_unparseable").sum() == 8


def test_the_real_supplied_data_sits_far_below_the_threshold(real_datasets, config):
    """Guards against a threshold so tight it would reject the supplied feed."""
    result = run_batch(BATCH, config)
    assert result.input_rows == 4999
    reasons = read_output(result.unsuccessful_path)["rejection_reasons"]
    assert reasons.str.contains("dob_unparseable").sum() == 0
