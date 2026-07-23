from datetime import date

import polars as pl
import pytest

from membership_pipeline.transform import (
    core_name_expr,
    first_name_expr,
    last_name_expr,
    parse_dob_expr,
)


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


def split_one(raw: str) -> tuple[str, str]:
    df = pl.DataFrame({"name": [raw]}, schema={"name": pl.String})
    row = df.select(
        first_name_expr().alias("first"), last_name_expr().alias("last")
    ).row(0)
    return row


def core_one(raw: str) -> str:
    df = pl.DataFrame({"name": [raw]}, schema={"name": pl.String})
    return df.select(core_name_expr().alias("core")).item()


def test_plain_two_token_name():
    assert split_one("William Dixon") == ("William", "Dixon")


@pytest.mark.parametrize(
    "prefix", ["Mr.", "Mrs.", "Ms.", "Miss", "Dr."]
)
def test_prefixes_are_stripped(prefix):
    assert split_one(f"{prefix} Scott Martinez") == ("Scott", "Martinez")


@pytest.mark.parametrize(
    "suffix", ["MD", "DDS", "DVM", "PhD", "Jr.", "Sr.", "II", "III", "IV"]
)
def test_suffixes_are_stripped(suffix):
    assert split_one(f"Arthur Hall {suffix}") == ("Arthur", "Hall")


def test_prefix_and_suffix_together():
    assert core_one("Mr. Larry Grimes MD") == "Larry Grimes"
    assert split_one("Mr. Larry Grimes MD") == ("Larry", "Grimes")


def test_stripping_is_case_insensitive():
    assert split_one("DR. samuel THOMPSON phd") == ("samuel", "THOMPSON")


def test_ordinary_name_that_looks_like_a_suffix_is_not_over_stripped():
    """'Ivy' starts with the letters of 'IV' but is a real name token."""
    assert split_one("Ivy Nelson") == ("Ivy", "Nelson")


def test_stacked_suffixes_are_all_stripped():
    """Two trailing honorifics must both go, not just the last one matched."""
    assert core_one("John Smith Jr. MD") == "John Smith"
    assert split_one("John Smith Jr. MD") == ("John", "Smith")


def test_stacked_prefixes_are_all_stripped():
    assert core_one("Dr. Prof. John Smith") == "John Smith"
    assert split_one("Dr. Prof. John Smith") == ("John", "Smith")


def test_stacking_does_not_over_strip_a_real_first_name():
    """Repeating the honorific group must not reach past the run into 'Ivy'."""
    assert split_one("Ivy Nelson") == ("Ivy", "Nelson")


def test_surrounding_and_repeated_whitespace_is_normalised():
    assert split_one("  Kristen   Horn  ") == ("Kristen", "Horn")


def test_empty_name_yields_empty_parts():
    assert split_one("   ") == ("", "")


from membership_pipeline.transform import normalised_mobile_expr


def mobile_one(raw: str) -> str:
    df = pl.DataFrame({"mobile_no": [raw]}, schema={"mobile_no": pl.String})
    return df.select(normalised_mobile_expr().alias("m")).item()


def test_spaces_are_stripped_from_mobile():
    assert mobile_one("6655 1251") == "66551251"


def test_digits_only_mobile_is_unchanged():
    assert mobile_one("40601711") == "40601711"


def test_mobile_leading_zeros_are_preserved():
    """A string column, not an integer -- 0 must survive."""
    assert mobile_one("06551251") == "06551251"


def test_assorted_punctuation_is_stripped_from_mobile():
    assert mobile_one("+65 6655-1251") == "6566551251"
