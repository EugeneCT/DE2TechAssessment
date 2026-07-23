"""Row-level cleaning and derivation of the membership application fields."""

from __future__ import annotations

import polars as pl

from membership_pipeline.config import (
    AGE_CUTOFF_DOB,
    HONORIFIC_PREFIXES,
    HONORIFIC_SUFFIXES,
)

# The separator carries the day/month convention in this feed: slash-with-year-last
# is month-first, dash-with-year-last is day-first. 978 rows have both leading fields
# <= 12 and are only resolvable by this rule, so the patterns are matched strictly and
# anything unrecognised becomes null rather than being guessed at.
DOB_FORMATS: tuple[tuple[str, str], ...] = (
    (r"^\d{4}-\d{2}-\d{2}$", "%Y-%m-%d"),
    (r"^\d{4}/\d{2}/\d{2}$", "%Y/%m/%d"),
    (r"^\d{2}/\d{2}/\d{4}$", "%m/%d/%Y"),
    (r"^\d{2}-\d{2}-\d{4}$", "%d-%m-%Y"),
)


def parse_dob_expr() -> pl.Expr:
    """Parse `date_of_birth` into a Date, yielding null for unrecognised values."""
    raw = pl.col("date_of_birth").str.strip_chars()

    expr = pl.when(raw.str.contains(DOB_FORMATS[0][0])).then(
        raw.str.to_date(DOB_FORMATS[0][1], strict=False)
    )
    for pattern, fmt in DOB_FORMATS[1:]:
        expr = expr.when(raw.str.contains(pattern)).then(
            raw.str.to_date(fmt, strict=False)
        )
    return expr.otherwise(None)


def _alternation(tokens: frozenset[str]) -> str:
    """Build a regex alternation from literal tokens, longest first.

    Longest-first matters so that `III` is tried before `II`; otherwise the
    shorter alternative wins and leaves a stray `I` behind.
    """
    escaped = (token.replace(".", r"\.") for token in tokens)
    return "|".join(sorted(escaped, key=len, reverse=True))


# `(?i)` is an inline case-insensitivity flag. `^`/`$` plus the mandatory `\s+`
# require a matched token to stand alone at the start/end of the string, which is
# what keeps "Ivy Nelson" intact -- "Nelson" is not itself an honorific token, so
# the suffix pattern never matches. The outer group repeats (`+`) so a run of
# stacked honorifics -- "John Smith Jr. MD" -- is stripped down to one token at a
# time until none remain, rather than stopping after the first one.
PREFIX_PATTERN = rf"(?i)^(?:(?:{_alternation(HONORIFIC_PREFIXES)})\s+)+"
SUFFIX_PATTERN = rf"(?i)(?:\s+(?:{_alternation(HONORIFIC_SUFFIXES)}))+$"


def core_name_expr() -> pl.Expr:
    """The applicant's name with honorific prefixes and suffixes removed."""
    return (
        pl.col("name")
        .str.strip_chars()
        .str.replace_all(r"\s+", " ")
        .str.replace(PREFIX_PATTERN, "")
        .str.replace(SUFFIX_PATTERN, "")
        .str.strip_chars()
    )


def first_name_expr() -> pl.Expr:
    return core_name_expr().str.split(" ").list.first().fill_null("")


def last_name_expr() -> pl.Expr:
    return core_name_expr().str.split(" ").list.last().fill_null("")


def normalised_mobile_expr() -> pl.Expr:
    """Digits only. 304 source values contain a space, which would otherwise
    fail the 8-digit check despite being valid 8-digit numbers."""
    return pl.col("mobile_no").str.replace_all(r"\D", "")


def formatted_dob_expr() -> pl.Expr:
    """Birth date rendered as YYYYMMDD; null when the source was unparseable."""
    return parse_dob_expr().dt.strftime("%Y%m%d")


def above_18_expr() -> pl.Expr:
    """True when the applicant was over 18 on 1 Jan 2022.

    An unparseable birthday cannot be shown to be over 18, so it is False rather
    than null -- the row is separately rejected as `dob_unparseable`.
    """
    return (parse_dob_expr() <= pl.lit(AGE_CUTOFF_DOB)).fill_null(False)


def add_derived_columns(df: pl.DataFrame) -> pl.DataFrame:
    """Apply every cleaning and derivation step to a raw application frame.

    Runs on all rows, including ones that will be rejected, so that the
    unsuccessful output stays diagnosable for downstream engineers. `date_of_birth`
    and `mobile_no` are overwritten with their cleaned forms below, so
    `raw_date_of_birth`/`raw_mobile_no` are emitted alongside them to preserve what
    the applicant actually submitted -- every expression in this single
    `with_columns` call is evaluated against the original frame, so aliasing over
    `date_of_birth`/`mobile_no` here does not affect what the `raw_*` expressions see.
    """
    return df.with_columns(
        first_name_expr().alias("first_name"),
        last_name_expr().alias("last_name"),
        parse_dob_expr().alias("dob_parsed"),
        pl.col("date_of_birth").alias("raw_date_of_birth"),
        pl.col("mobile_no").alias("raw_mobile_no"),
        formatted_dob_expr().alias("date_of_birth"),
        normalised_mobile_expr().alias("mobile_no"),
        above_18_expr().alias("above_18"),
    )
