"""Configuration and business constants for the membership pipeline."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

# "Over 18 as of 1 Jan 2022": someone born 2004-01-01 turns exactly 18 that day,
# which is not *over* 18, so the last qualifying birth date is 2003-12-31.
AGE_CUTOFF_DOB = date(2003, 12, 31)

ALLOWED_TLDS = ("com", "net")

PROVIDER_ALLOWLIST = frozenset({
    "gmail.com", "googlemail.com", "hotmail.com", "outlook.com", "live.com",
    "msn.com", "yahoo.com", "ymail.com", "icloud.com", "me.com", "aol.com",
    "protonmail.com", "proton.me", "gmx.com", "zoho.com", "yandex.com", "mail.com",
})

VALID_EMAIL_POLICIES = frozenset({"tld", "provider_allowlist"})

DEFAULT_DATA_ROOT = Path(__file__).resolve().parents[2] / "data"


# A batch in which this fraction of rows or more has an unparseable birthday is
# treated as suspect rather than merely low-quality. See `Config` below and
# `pipeline.check_dob_parse_rate` for what that guards against.
DEFAULT_MAX_DOB_UNPARSEABLE_RATE = 0.10


@dataclass(frozen=True)
class Config:
    data_root: Path
    email_domain_policy: str
    # Rejecting a birthday is normal; rejecting a *large share* of them in one
    # batch is the signature of the feed changing its day/month convention,
    # which the parser cannot detect per-row. See A3 in /assumptions.md.
    max_dob_unparseable_rate: float = DEFAULT_MAX_DOB_UNPARSEABLE_RATE

    @property
    def incoming_dir(self) -> Path:
        return self.data_root / "incoming"

    @property
    def archive_dir(self) -> Path:
        return self.data_root / "archive"

    @property
    def successful_dir(self) -> Path:
        return self.data_root / "successful"

    @property
    def unsuccessful_dir(self) -> Path:
        return self.data_root / "unsuccessful"

    @property
    def duplicates_dir(self) -> Path:
        return self.data_root / "duplicates"

    @property
    def ledger_path(self) -> Path:
        return self.data_root / ".processed_ledger.jsonl"


def load_config(
    data_root: Path | None = None, email_domain_policy: str | None = None
) -> Config:
    """Build a `Config`, taking each field from its argument or the environment.

    Both fields are injectable for the same reason: a caller (a test, or a run
    that needs a non-default policy) should not have to mutate `os.environ` to
    override one of them while passing the other directly.
    """
    policy = email_domain_policy or os.environ.get("EMAIL_DOMAIN_POLICY", "tld")
    if policy not in VALID_EMAIL_POLICIES:
        raise ValueError(
            f"Unknown EMAIL_DOMAIN_POLICY {policy!r}; "
            f"expected one of {sorted(VALID_EMAIL_POLICIES)}"
        )

    if data_root is None:
        env_root = os.environ.get("PIPELINE_DATA_ROOT")
        data_root = Path(env_root) if env_root else DEFAULT_DATA_ROOT

    raw_rate = os.environ.get("MAX_DOB_UNPARSEABLE_RATE")
    if raw_rate is None:
        rate = DEFAULT_MAX_DOB_UNPARSEABLE_RATE
    else:
        try:
            rate = float(raw_rate)
        except ValueError:
            raise ValueError(
                f"MAX_DOB_UNPARSEABLE_RATE must be a number between 0 and 1, got {raw_rate!r}"
            ) from None
        if not 0.0 <= rate <= 1.0:
            raise ValueError(
                f"MAX_DOB_UNPARSEABLE_RATE must be between 0 and 1, got {rate}"
            )

    return Config(
        data_root=data_root,
        email_domain_policy=policy,
        max_dob_unparseable_rate=rate,
    )
