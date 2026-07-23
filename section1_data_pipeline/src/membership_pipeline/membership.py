"""Membership ID minting for successful applications."""

from __future__ import annotations

import hashlib

import polars as pl

HASH_LENGTH = 5


def membership_id(last_name: str, dob_yyyymmdd: str) -> str:
    """`<last_name>_<sha256(YYYYMMDD)[:5]>` as specified by the brief.

    Not unique: applicants sharing a surname and a birthday mint the same ID.
    """
    digest = hashlib.sha256(dob_yyyymmdd.encode("utf-8")).hexdigest()[:HASH_LENGTH]
    return f"{last_name}_{digest}"


def membership_id_expr() -> pl.Expr:
    """Vectorised form of `membership_id` over `last_name` and `date_of_birth`."""
    return pl.struct("last_name", "date_of_birth").map_elements(
        lambda row: membership_id(row["last_name"], row["date_of_birth"]),
        return_dtype=pl.String,
    )
