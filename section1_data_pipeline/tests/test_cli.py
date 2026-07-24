"""Tests for the `python -m membership_pipeline` entry point.

`main` is thin, but it is the interface the README tells a reader to use, and
it owns two decisions nothing else covers: the default batch id, and how the
flags map onto `run_batch`'s arguments.
"""

from datetime import UTC, datetime

import pytest

from membership_pipeline.__main__ import main


@pytest.fixture
def cli_env(monkeypatch, data_root):
    """Point the CLI at a temporary data root via the environment it reads."""
    monkeypatch.setenv("PIPELINE_DATA_ROOT", str(data_root))
    monkeypatch.setenv("EMAIL_DOMAIN_POLICY", "tld")
    return data_root


def write_batch(data_root, *rows):
    path = data_root / "incoming" / "a.csv"
    header = "name,email,date_of_birth,mobile_no\n"
    path.write_text(header + "".join(row + "\n" for row in rows), encoding="utf-8")
    return path


VALID = "John Smith,john@example.com,2000-01-01,12345678"
INVALID = "Jane Doe,jane@example.org,2000-01-01,123"


def test_exit_code_is_zero_on_a_successful_run(cli_env, monkeypatch):
    write_batch(cli_env, VALID)
    monkeypatch.setattr("sys.argv", ["membership_pipeline", "--batch-id", "B1"])
    assert main() == 0


def test_batch_id_argument_names_the_output_files(cli_env, monkeypatch):
    write_batch(cli_env, VALID, INVALID)
    monkeypatch.setattr("sys.argv", ["membership_pipeline", "--batch-id", "B1"])
    main()
    assert (cli_env / "successful" / "successful_B1.csv").exists()
    assert (cli_env / "unsuccessful" / "unsuccessful_B1.csv").exists()


def test_default_batch_id_is_the_current_utc_hour(cli_env, monkeypatch):
    """Truncating to the hour is what makes two runs inside one hour a retry
    that overwrites, rather than two batches that both publish."""
    write_batch(cli_env, VALID)
    monkeypatch.setattr("sys.argv", ["membership_pipeline"])
    main()

    expected = datetime.now(UTC).strftime("%Y%m%dT%H00")
    assert (cli_env / "successful" / f"successful_{expected}.csv").exists()


def test_no_archive_leaves_the_input_in_the_drop_folder(cli_env, monkeypatch):
    source = write_batch(cli_env, VALID)
    monkeypatch.setattr(
        "sys.argv", ["membership_pipeline", "--batch-id", "B1", "--no-archive"]
    )
    main()

    assert source.exists(), "--no-archive must not consume the input"
    assert list((cli_env / "archive").glob("**/*.csv")) == []


def test_archiving_is_the_default(cli_env, monkeypatch):
    source = write_batch(cli_env, VALID)
    monkeypatch.setattr("sys.argv", ["membership_pipeline", "--batch-id", "B1"])
    main()

    assert not source.exists()
    assert len(list((cli_env / "archive" / "B1").glob("*.csv"))) == 1


def test_ignore_ledger_reprocesses_content_a_later_batch_would_skip(cli_env, monkeypatch):
    """The recovery path: same bytes, new batch id, normally a duplicate."""
    write_batch(cli_env, VALID)
    monkeypatch.setattr(
        "sys.argv", ["membership_pipeline", "--batch-id", "B1", "--no-archive"]
    )
    main()

    monkeypatch.setattr(
        "sys.argv", ["membership_pipeline", "--batch-id", "B2", "--no-archive"]
    )
    main()
    assert not (cli_env / "successful" / "successful_B2.csv").exists(), (
        "without --ignore-ledger the identical content is a duplicate"
    )

    monkeypatch.setattr(
        "sys.argv",
        ["membership_pipeline", "--batch-id", "B3", "--no-archive", "--ignore-ledger"],
    )
    main()
    assert (cli_env / "successful" / "successful_B3.csv").exists()


def test_ignore_ledger_does_not_record_the_run(cli_env, monkeypatch):
    """A recovery run must leave the ledger exactly as it found it, or it would
    steal checksum ownership from the batch that legitimately processed first."""
    write_batch(cli_env, VALID)
    monkeypatch.setattr(
        "sys.argv", ["membership_pipeline", "--batch-id", "B1", "--no-archive"]
    )
    main()
    before = (cli_env / ".processed_ledger.jsonl").read_text(encoding="utf-8")

    monkeypatch.setattr(
        "sys.argv",
        ["membership_pipeline", "--batch-id", "B2", "--no-archive", "--ignore-ledger"],
    )
    main()
    after = (cli_env / ".processed_ledger.jsonl").read_text(encoding="utf-8")

    assert before == after


def test_an_unknown_policy_in_the_environment_is_rejected(cli_env, monkeypatch):
    monkeypatch.setenv("EMAIL_DOMAIN_POLICY", "nonsense")
    monkeypatch.setattr("sys.argv", ["membership_pipeline", "--batch-id", "B1"])
    with pytest.raises(ValueError, match="Unknown EMAIL_DOMAIN_POLICY"):
        main()


def test_summary_line_reports_the_split(cli_env, monkeypatch, capsys):
    write_batch(cli_env, VALID, INVALID)
    monkeypatch.setattr("sys.argv", ["membership_pipeline", "--batch-id", "B1"])
    main()

    out = capsys.readouterr().out
    assert "batch=B1" in out
    assert "in=2" in out
    assert "successful=1" in out
    assert "unsuccessful=1" in out
