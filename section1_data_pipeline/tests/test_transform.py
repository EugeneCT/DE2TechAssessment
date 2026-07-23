from datetime import date

import polars as pl
import pytest

from membership_pipeline.transform import parse_dob_expr


def parse_one(raw: str):
    """Run the expression over a single value and return the parsed date."""
    df = pl.DataFrame({"date_of_birth": [raw]}, schema={"date_of_birth": pl.String})
    return df.select(parse_dob_expr().alias("dob")).item()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1986-01-10", date(1986, 1, 10)),   # YYYY-MM-DD
        ("1986/01/10", date(1986, 1, 10)),   # YYYY/MM/DD
        ("07/03/2016", date(2016, 7, 3)),    # MM/DD/YYYY -> 3 July
        ("14-03-1973", date(1973, 3, 14)),   # DD-MM-YYYY -> 14 March
    ],
)
def test_each_known_format_parses(raw, expected):
    assert parse_one(raw) == expected


def test_separator_disambiguates_when_both_fields_are_under_13():
    """03/04/2005 and 03-04-2005 are the same digits but different dates."""
    assert parse_one("03/04/2005") == date(2005, 3, 4)   # slash -> month first
    assert parse_one("03-04-2005") == date(2005, 4, 3)   # dash  -> day first


def test_surrounding_whitespace_is_tolerated():
    assert parse_one("  1986-01-10  ") == date(1986, 1, 10)


@pytest.mark.parametrize(
    "raw",
    ["", "not-a-date", "1986-13-01", "31-02-1990", "10/31/199", "19860110"],
)
def test_unparseable_values_return_null(raw):
    assert parse_one(raw) is None
