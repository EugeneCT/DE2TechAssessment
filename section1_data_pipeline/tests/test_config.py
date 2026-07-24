from datetime import date
from pathlib import Path

import pytest

from membership_pipeline.config import (
    AGE_CUTOFF_DOB,
    VALID_EMAIL_POLICIES,
    Config,
    load_config,
)


def test_age_cutoff_is_end_of_2003():
    """Over 18 as of 2022-01-01 means born on or before 2003-12-31."""
    assert date(2003, 12, 31) == AGE_CUTOFF_DOB


def test_default_email_policy_is_tld(monkeypatch, tmp_path):
    monkeypatch.delenv("EMAIL_DOMAIN_POLICY", raising=False)
    assert load_config(data_root=tmp_path).email_domain_policy == "tld"


def test_email_policy_read_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("EMAIL_DOMAIN_POLICY", "provider_allowlist")
    assert load_config(data_root=tmp_path).email_domain_policy == "provider_allowlist"


def test_unknown_email_policy_is_rejected(monkeypatch, tmp_path):
    monkeypatch.setenv("EMAIL_DOMAIN_POLICY", "wishful_thinking")
    with pytest.raises(ValueError, match="wishful_thinking"):
        load_config(data_root=tmp_path)


def test_all_policies_are_known():
    assert {"tld", "provider_allowlist"} == VALID_EMAIL_POLICIES


def test_config_exposes_the_four_data_directories(tmp_path):
    config = Config(data_root=tmp_path, email_domain_policy="tld")
    assert config.incoming_dir == tmp_path / "incoming"
    assert config.archive_dir == tmp_path / "archive"
    assert config.successful_dir == tmp_path / "successful"
    assert config.unsuccessful_dir == tmp_path / "unsuccessful"


def test_config_exposes_the_duplicates_directory_and_ledger_path(tmp_path):
    config = Config(data_root=tmp_path, email_domain_policy="tld")
    assert config.duplicates_dir == tmp_path / "duplicates"
    assert config.ledger_path == tmp_path / ".processed_ledger.jsonl"


def test_load_config_uses_package_data_root_by_default(monkeypatch):
    monkeypatch.delenv("PIPELINE_DATA_ROOT", raising=False)
    assert load_config().data_root.name == "data"


def test_data_root_read_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("PIPELINE_DATA_ROOT", str(tmp_path / "elsewhere"))
    assert load_config().data_root == Path(tmp_path / "elsewhere")


def test_email_policy_can_be_passed_directly_without_the_environment(
    monkeypatch, tmp_path
):
    """The policy is injectable like data_root: overriding one must not require
    mutating os.environ while the other is passed as an argument."""
    monkeypatch.setenv("EMAIL_DOMAIN_POLICY", "tld")
    config = load_config(data_root=tmp_path, email_domain_policy="provider_allowlist")
    assert config.email_domain_policy == "provider_allowlist"


def test_a_directly_passed_invalid_policy_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="Unknown EMAIL_DOMAIN_POLICY"):
        load_config(data_root=tmp_path, email_domain_policy="nonsense")
