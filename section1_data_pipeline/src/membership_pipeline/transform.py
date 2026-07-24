"""Row-level cleaning and derivation of the membership application fields."""

from __future__ import annotations

from typing import Any, cast

import polars as pl
from nameparser import HumanName

from membership_pipeline.config import AGE_CUTOFF_DOB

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

    # Deliberately `Any`: polars' when/then builder returns a different class at
    # each link in the chain (`Then` after the first `.then()`, `ChainedThen`
    # after every later one), so a single accumulator cannot carry one static
    # type. The chain is closed by `.otherwise()` below, which returns `pl.Expr`.
    expr: Any = pl.when(raw.str.contains(DOB_FORMATS[0][0])).then(
        raw.str.to_date(DOB_FORMATS[0][1], strict=False)
    )
    for pattern, fmt in DOB_FORMATS[1:]:
        expr = expr.when(raw.str.contains(pattern)).then(
            raw.str.to_date(fmt, strict=False)
        )
    # `.otherwise()` closes the chain and does return an Expr; the cast is only
    # needed because `expr` above is deliberately `Any` (see the comment there).
    return cast(pl.Expr, expr.otherwise(None))


def _split_name(raw: str) -> dict[str, str]:
    """Parse one raw name into {core, first, last} via `nameparser`.

    `nameparser` handles honorific prefixes/suffixes, nobiliary particles
    (`van`, `de la`) and "Last, First" ordering -- all of which the previous
    hand-rolled regex either didn't attempt or got wrong.
    """
    h = HumanName(raw)
    first = h.first
    # A single-token name (e.g. "Cher") parses to an empty `last`; fall back to
    # `first` so the membership ID hash never mints a malformed `_<hash>` with
    # no surname.
    last = h.last or h.first
    core = " ".join(part for part in (h.first, h.middle, h.last) if part)
    return {"core": core, "first": first, "last": last}


_NAME_PARTS_DTYPE = pl.Struct({"core": pl.String, "first": pl.String, "last": pl.String})

# One `map_elements` definition, shared by the three accessors below via
# `.struct.field(...)`, so the parsing logic has a single source of truth.
#
# Polars does not common-subexpression-eliminate `map_elements` (Python UDF)
# nodes, so referencing this expression twice in one `with_columns` re-parses
# every name twice. `add_derived_columns` therefore materialises it into a
# column once and reads the fields off that column -- measured at 9,998 calls
# for 4,999 rows before, 4,999 after. The accessors below are for single-column
# use (and unit tests), where the question does not arise.
_NAME_PARTS_COLUMN = "_name_parts"
_NAME_PARTS_EXPR = pl.col("name").map_elements(_split_name, return_dtype=_NAME_PARTS_DTYPE)


def core_name_expr() -> pl.Expr:
    """The applicant's name with honorific prefixes and suffixes removed."""
    return _NAME_PARTS_EXPR.struct.field("core")


def first_name_expr() -> pl.Expr:
    return _NAME_PARTS_EXPR.struct.field("first")


def last_name_expr() -> pl.Expr:
    return _NAME_PARTS_EXPR.struct.field("last")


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
    the applicant actually submitted -- every expression in the second
    `with_columns` call is evaluated against the frame as it was before that call,
    so aliasing over `date_of_birth`/`mobile_no` there does not affect what the
    `raw_*` expressions see.

    The name struct is materialised in its own first pass rather than being read
    twice in the second one: `map_elements` is not common-subexpression-eliminated,
    so deriving `first_name` and `last_name` from the shared expression directly
    would run `nameparser` twice per row.
    """
    return (
        df.with_columns(_NAME_PARTS_EXPR.alias(_NAME_PARTS_COLUMN))
        .with_columns(
            pl.col(_NAME_PARTS_COLUMN).struct.field("first").alias("first_name"),
            pl.col(_NAME_PARTS_COLUMN).struct.field("last").alias("last_name"),
            parse_dob_expr().alias("dob_parsed"),
            pl.col("date_of_birth").alias("raw_date_of_birth"),
            pl.col("mobile_no").alias("raw_mobile_no"),
            formatted_dob_expr().alias("date_of_birth"),
            normalised_mobile_expr().alias("mobile_no"),
            above_18_expr().alias("above_18"),
        )
        .drop(_NAME_PARTS_COLUMN)
    )
