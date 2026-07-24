import logging

import polars as pl
import pytest

from membership_pipeline.ingest import RAW_COLUMNS, discover_input_files, read_applications

HEADER = "name,email,date_of_birth,mobile_no\n"


def write_csv(path, *rows):
    path.write_text(HEADER + "".join(row + "\n" for row in rows), encoding="utf-8")
    return path


def test_discovery_finds_csvs_sorted_by_name(tmp_path):
    write_csv(tmp_path / "b.csv", "B B,b@x.com,2000-01-01,12345678")
    write_csv(tmp_path / "a.csv", "A A,a@x.com,2000-01-01,12345678")
    assert [p.name for p in discover_input_files(tmp_path)] == ["a.csv", "b.csv"]


def test_discovery_ignores_non_csv_and_temp_files(tmp_path):
    write_csv(tmp_path / "real.csv", "A A,a@x.com,2000-01-01,12345678")
    (tmp_path / "notes.txt").write_text("ignore me", encoding="utf-8")
    (tmp_path / ".partial.csv.tmp").write_text("ignore me", encoding="utf-8")
    assert [p.name for p in discover_input_files(tmp_path)] == ["real.csv"]


def test_discovery_of_empty_folder_returns_empty_list(tmp_path):
    assert discover_input_files(tmp_path) == []


def test_discovery_of_missing_folder_returns_empty_list(tmp_path):
    assert discover_input_files(tmp_path / "nope") == []


def test_every_column_is_read_as_string(tmp_path):
    p = write_csv(tmp_path / "a.csv", "A A,a@x.com,2000-01-01,06551251")
    df = read_applications([p])
    for column in RAW_COLUMNS:
        assert df.schema[column] == pl.String


def test_numeric_looking_mobile_keeps_its_leading_zero(tmp_path):
    p = write_csv(tmp_path / "a.csv", "A A,a@x.com,2000-01-01,06551251")
    assert read_applications([p])["mobile_no"][0] == "06551251"


def test_spaced_mobile_survives_the_read(tmp_path):
    p = write_csv(tmp_path / "a.csv", "A A,a@x.com,2000-01-01,6655 1251")
    assert read_applications([p])["mobile_no"][0] == "6655 1251"


def test_multiple_files_are_concatenated_with_their_source(tmp_path):
    a = write_csv(tmp_path / "a.csv", "A A,a@x.com,2000-01-01,12345678")
    b = write_csv(tmp_path / "b.csv", "B B,b@x.com,2000-01-02,12345679")
    df = read_applications([a, b])
    assert df.height == 2
    assert df["source_file"].to_list() == ["a.csv", "b.csv"]


def test_reading_no_files_gives_an_empty_frame_with_the_right_schema():
    df = read_applications([])
    assert df.height == 0
    assert set(RAW_COLUMNS).issubset(df.columns)
    assert "source_file" in df.columns


def test_file_with_wrong_columns_is_rejected(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("first,last\nA,B\n", encoding="utf-8")
    with pytest.raises(ValueError, match="bad.csv"):
        read_applications([bad])


def test_unconsumed_columns_are_dropped_but_logged(tmp_path, caplog):
    """A producer quietly adding a field should be visible in the log rather
    than silently discarded."""
    path = tmp_path / "extra.csv"
    path.write_text(
        "name,email,date_of_birth,mobile_no,loyalty_tier\n"
        "John Smith,john@example.com,2000-01-01,12345678,gold\n",
        encoding="utf-8",
    )

    with caplog.at_level(logging.INFO):
        frame = read_applications([path])

    assert "loyalty_tier" not in frame.columns
    assert "loyalty_tier" in caplog.text
