"""Row-level cleaning and derivation of the membership application fields."""

from __future__ import annotations

import polars as pl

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
