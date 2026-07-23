"""Validity checks that decide whether an application succeeds."""

from __future__ import annotations

import polars as pl
from email_validator import EmailNotValidError, validate_email


def is_rfc_valid_email(address: str) -> bool:
    """RFC 5322 / IDNA well-formedness.

    `check_deliverability` stays off deliberately: it performs live DNS MX lookups,
    which would make the pipeline's output depend on network state and vary between
    runs. Domain acceptability is a separate, configurable policy.
    """
    try:
        validate_email(address, check_deliverability=False)
    except (EmailNotValidError, ValueError):
        return False
    return True


def rfc_valid_email_expr() -> pl.Expr:
    return (
        pl.col("email")
        .fill_null("")
        .map_elements(is_rfc_valid_email, return_dtype=pl.Boolean)
    )
