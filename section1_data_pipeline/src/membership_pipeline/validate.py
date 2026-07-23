"""Validity checks that decide whether an application succeeds."""

from __future__ import annotations

import polars as pl
from email_validator import EmailNotValidError, validate_email

from membership_pipeline.config import (
    ALLOWED_TLDS,
    LITERAL_EMAIL_DOMAINS,
    PROVIDER_ALLOWLIST,
    VALID_EMAIL_POLICIES,
)


def is_rfc_valid_email(address: str) -> bool:
    """RFC 5322 / IDNA well-formedness.

    `check_deliverability` stays off deliberately: it performs live DNS MX lookups,
    which would make the pipeline's output depend on network state and vary between
    runs. Domain acceptability is a separate, configurable policy.
    """
    try:
        validate_email(address, check_deliverability=False)
    except (EmailNotValidError, ValueError):
        # EmailNotValidError already subclasses ValueError; the broader catch is
        # deliberate and fail-closed, so any stray ValueError is also treated as invalid.
        return False
    return True


def rfc_valid_email_expr() -> pl.Expr:
    return (
        pl.col("email")
        .fill_null("")
        .map_elements(is_rfc_valid_email, return_dtype=pl.Boolean)
    )


def domain_allowed_expr(policy: str) -> pl.Expr:
    """Whether the address's domain satisfies the configured policy."""
    if policy not in VALID_EMAIL_POLICIES:
        raise ValueError(
            f"Unknown email domain policy {policy!r}; "
            f"expected one of {sorted(VALID_EMAIL_POLICIES)}"
        )

    address = pl.col("email").fill_null("").str.strip_chars().str.to_lowercase()

    if policy == "literal":
        # The brief's exact wording. Matches nothing in the supplied data.
        return pl.any_horizontal(
            *[address.str.ends_with(f"@{domain}") for domain in LITERAL_EMAIL_DOMAINS]
        )

    # Everything after the final '@' is the domain.
    domain = address.str.split("@").list.last()

    if policy == "provider_allowlist":
        return domain.is_in(list(PROVIDER_ALLOWLIST))

    return pl.any_horizontal(
        *[domain.str.ends_with(f".{tld}") for tld in ALLOWED_TLDS]
    )


MOBILE_DIGITS = 8

REASON_CODES: tuple[str, ...] = (
    "missing_name",
    "dob_unparseable",
    "mobile_not_8_digits",
    "not_above_18",
    "email_invalid_format",
    "email_domain_not_allowed",
)


def _rule_expressions(policy: str) -> list[tuple[str, pl.Expr]]:
    """(reason code, expression that is True when the row PASSES that rule)."""
    return [
        ("missing_name", pl.col("name").str.strip_chars().str.len_chars() > 0),
        ("dob_unparseable", pl.col("dob_parsed").is_not_null()),
        ("mobile_not_8_digits", pl.col("mobile_no").str.len_chars() == MOBILE_DIGITS),
        ("not_above_18", pl.col("above_18")),
        ("email_invalid_format", rfc_valid_email_expr()),
        ("email_domain_not_allowed", domain_allowed_expr(policy)),
    ]


def add_rejection_reasons(df: pl.DataFrame, policy: str) -> pl.DataFrame:
    """Add `rejection_reasons`: a ';'-joined list of every failed rule.

    An empty string means the application succeeded. Reasons appear in the fixed
    order of REASON_CODES so the output is stable and diffable.
    """
    rules = _rule_expressions(policy)
    flags = [
        pl.when(passes).then(pl.lit(None, dtype=pl.String)).otherwise(pl.lit(code))
        for code, passes in rules
    ]
    return df.with_columns(
        pl.concat_list(*flags).list.drop_nulls().list.join(";").alias("rejection_reasons")
    )
