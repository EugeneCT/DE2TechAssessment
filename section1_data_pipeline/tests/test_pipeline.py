import polars as pl

from membership_pipeline.pipeline import atomic_write_csv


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
