import shutil
from pathlib import Path

import polars as pl
import pytest

from membership_pipeline.config import Config

REPO_ROOT = Path(__file__).resolve().parents[2]
RAW_DATASETS = (
    REPO_ROOT / "applications_dataset_1.csv",
    REPO_ROOT / "applications_dataset_2.csv",
)


@pytest.fixture
def data_root(tmp_path: Path) -> Path:
    # Every directory `Config` exposes, so a test never depends on which of them
    # the pipeline happens to create on demand.
    for name in ("incoming", "archive", "successful", "unsuccessful", "duplicates"):
        (tmp_path / name).mkdir()
    return tmp_path


@pytest.fixture
def config(data_root: Path) -> Config:
    return Config(data_root=data_root, email_domain_policy="tld")


@pytest.fixture
def real_datasets(data_root: Path) -> Path:
    """The drop folder seeded with both real datasets (4,999 rows)."""
    for dataset in RAW_DATASETS:
        shutil.copy(dataset, data_root / "incoming" / dataset.name)
    return data_root


def read_output(path: Path | None) -> pl.DataFrame:
    """Read a published batch output.

    `BatchResult`'s output paths are `Path | None` because a batch that finds
    nothing to process publishes nothing. Callers here have just run a non-empty
    batch, so the assert states that precondition once rather than each call
    site silently assuming it.
    """
    assert path is not None, "a non-empty batch must publish both output files"
    return pl.read_csv(path)
