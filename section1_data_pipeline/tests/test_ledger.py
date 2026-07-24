import json
import logging

from membership_pipeline.ledger import append_ledger, file_checksum, load_ledger


def test_checksum_is_stable_across_calls(tmp_path):
    target = tmp_path / "a.csv"
    target.write_text("name,email,date_of_birth,mobile_no\n", encoding="utf-8")
    assert file_checksum(target) == file_checksum(target)


def test_checksum_changes_when_content_changes(tmp_path):
    target = tmp_path / "a.csv"
    target.write_text("one", encoding="utf-8")
    first = file_checksum(target)
    target.write_text("two", encoding="utf-8")
    assert file_checksum(target) != first


def test_checksum_matches_hashlib_directly(tmp_path):
    import hashlib

    target = tmp_path / "a.csv"
    target.write_bytes(b"some file content")
    assert file_checksum(target) == hashlib.sha256(b"some file content").hexdigest()


def test_missing_ledger_file_returns_empty_dict(tmp_path):
    assert load_ledger(tmp_path / "nope.jsonl") == {}


def test_load_ledger_keys_records_by_checksum(tmp_path):
    path = tmp_path / "ledger.jsonl"
    append_ledger(path, {"checksum": "abc123", "filename": "a.csv", "batch_id": "B1"})
    append_ledger(path, {"checksum": "def456", "filename": "b.csv", "batch_id": "B1"})

    ledger = load_ledger(path)
    assert set(ledger) == {"abc123", "def456"}
    assert ledger["abc123"]["filename"] == "a.csv"


def test_a_malformed_line_is_skipped_with_a_warning_not_a_crash(tmp_path, caplog):
    path = tmp_path / "ledger.jsonl"
    path.write_text(
        '{"checksum": "abc123", "filename": "a.csv", "batch_id": "B1"}\n'
        "not json at all\n"
        '{"checksum": "def456", "filename": "b.csv", "batch_id": "B1"}\n',
        encoding="utf-8",
    )

    with caplog.at_level(logging.WARNING):
        ledger = load_ledger(path)

    assert set(ledger) == {"abc123", "def456"}
    assert "line 2" in caplog.text


def test_a_line_missing_a_checksum_is_skipped_with_a_warning(tmp_path, caplog):
    path = tmp_path / "ledger.jsonl"
    path.write_text('{"filename": "a.csv", "batch_id": "B1"}\n', encoding="utf-8")

    with caplog.at_level(logging.WARNING):
        ledger = load_ledger(path)

    assert ledger == {}
    assert "line 1" in caplog.text


def test_blank_lines_are_ignored_without_a_warning(tmp_path, caplog):
    path = tmp_path / "ledger.jsonl"
    path.write_text(
        '\n{"checksum": "abc123", "filename": "a.csv", "batch_id": "B1"}\n\n',
        encoding="utf-8",
    )

    with caplog.at_level(logging.WARNING):
        ledger = load_ledger(path)

    assert set(ledger) == {"abc123"}
    assert caplog.text == ""


def test_append_ledger_creates_parent_directories(tmp_path):
    path = tmp_path / "nested" / "dir" / "ledger.jsonl"
    append_ledger(path, {"checksum": "abc123"})
    assert path.exists()


def test_append_ledger_writes_one_json_object_per_line(tmp_path):
    path = tmp_path / "ledger.jsonl"
    append_ledger(path, {"checksum": "abc123", "filename": "a.csv"})
    append_ledger(path, {"checksum": "def456", "filename": "b.csv"})

    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2

    ledger = load_ledger(path)
    assert ledger["abc123"]["filename"] == "a.csv"
    assert ledger["def456"]["filename"] == "b.csv"


def test_first_append_for_the_same_checksum_wins_on_reload(tmp_path, caplog):
    """A later record for a checksum already in the ledger -- e.g. an
    `--ignore-ledger` recovery run reprocessing the same content under a
    different batch id -- must not steal ownership from whichever batch
    processed it first, and the collision must be logged, not silent."""
    path = tmp_path / "ledger.jsonl"
    append_ledger(path, {"checksum": "abc123", "batch_id": "B1"})
    append_ledger(path, {"checksum": "abc123", "batch_id": "B2", "rows": 42})

    with caplog.at_level(logging.WARNING):
        ledger = load_ledger(path)

    assert ledger["abc123"] == {"checksum": "abc123", "batch_id": "B1"}
    assert "B1" in caplog.text
    assert "B2" in caplog.text


def test_append_ledger_writes_several_records_in_one_call(tmp_path):
    """A batched write must produce exactly the file a per-record loop would."""
    path = tmp_path / "led.jsonl"
    append_ledger(path, {"checksum": "a"}, {"checksum": "b"}, {"checksum": "c"})

    assert [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] == [
        {"checksum": "a"},
        {"checksum": "b"},
        {"checksum": "c"},
    ]
    assert set(load_ledger(path)) == {"a", "b", "c"}


def test_append_ledger_with_no_records_leaves_the_file_alone(tmp_path):
    """An empty batch must not create the ledger, so a run that processed
    nothing is indistinguishable from one that never ran."""
    path = tmp_path / "led.jsonl"
    append_ledger(path)
    assert not path.exists()
