from datetime import date

import polars as pl
import pytest

from membership_pipeline.transform import (
    above_18_expr,
    add_derived_columns,
    core_name_expr,
    first_name_expr,
    formatted_dob_expr,
    last_name_expr,
    normalised_mobile_expr,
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
    return df.select(
        first_name_expr().alias("first"), last_name_expr().alias("last")
    ).row(0)


def core_one(raw: str) -> str:
    df = pl.DataFrame({"name": [raw]}, schema={"name": pl.String})
    return str(df.select(core_name_expr().alias("core")).item())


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


def test_surrounding_and_repeated_whitespace_is_normalised():
    assert split_one("  Kristen   Horn  ") == ("Kristen", "Horn")


def test_empty_name_yields_empty_parts():
    assert split_one("   ") == ("", "")


def test_nobiliary_particle_stays_with_the_surname():
    assert split_one("Ludwig van Beethoven") == ("Ludwig", "van Beethoven")


def test_multi_word_nobiliary_particle_stays_with_the_surname():
    assert split_one("Maria de la Cruz") == ("Maria", "de la Cruz")


def test_last_comma_first_ordering_is_understood():
    assert split_one("Smith, John") == ("John", "Smith")


def test_mononym_falls_back_to_first_name_as_last():
    """A single-token name has no surname for nameparser to find; falling back
    to the first name avoids minting a malformed `_<hash>` membership ID."""
    assert split_one("Cher") == ("Cher", "Cher")


def mobile_one(raw: str) -> str:
    df = pl.DataFrame({"mobile_no": [raw]}, schema={"mobile_no": pl.String})
    return str(df.select(normalised_mobile_expr().alias("m")).item())


def test_spaces_are_stripped_from_mobile():
    assert mobile_one("6655 1251") == "66551251"


def test_digits_only_mobile_is_unchanged():
    assert mobile_one("40601711") == "40601711"


def test_mobile_leading_zeros_are_preserved():
    """A string column, not an integer -- 0 must survive."""
    assert mobile_one("06551251") == "06551251"


def test_assorted_punctuation_is_stripped_from_mobile():
    assert mobile_one("+65 6655-1251") == "6566551251"


def above_18_one(raw: str) -> bool:
    df = pl.DataFrame({"date_of_birth": [raw]}, schema={"date_of_birth": pl.String})
    return bool(df.select(above_18_expr().alias("a")).item())


def test_formatted_dob_is_yyyymmdd():
    df = pl.DataFrame({"date_of_birth": ["14-03-1973"]}, schema={"date_of_birth": pl.String})
    assert df.select(formatted_dob_expr().alias("d")).item() == "19730314"


def test_formatted_dob_is_null_when_unparseable():
    df = pl.DataFrame({"date_of_birth": ["garbage"]}, schema={"date_of_birth": pl.String})
    assert df.select(formatted_dob_expr().alias("d")).item() is None


def test_above_18_boundary_is_end_of_2003():
    assert above_18_one("2003-12-31") is True    # last qualifying day
    assert above_18_one("2004-01-01") is False   # turns exactly 18 on 2022-01-01
    assert above_18_one("1950-01-07") is True
    assert above_18_one("2018-12-25") is False


def test_above_18_is_false_when_dob_unparseable():
    assert above_18_one("garbage") is False


def test_add_derived_columns_produces_the_full_schema():
    df = pl.DataFrame(
        {
            "name": ["Mr. Larry Grimes MD"],
            "email": ["Larry_Grimes@example.com"],
            "date_of_birth": ["14-03-1973"],
            "mobile_no": ["6655 1251"],
        },
        schema=dict.fromkeys(("name", "email", "date_of_birth", "mobile_no"), pl.String),
    )
    out = add_derived_columns(df)
    assert out["first_name"][0] == "Larry"
    assert out["last_name"][0] == "Grimes"
    assert out["date_of_birth"][0] == "19730314"
    assert out["mobile_no"][0] == "66551251"
    assert out["above_18"][0] is True
    assert out["dob_parsed"].dtype == pl.Date


def test_add_derived_columns_preserves_raw_dob_when_unparseable():
    """A rejected row must keep what the applicant actually submitted."""
    df = pl.DataFrame(
        {
            "name": ["Larry Grimes"],
            "email": ["larry@example.com"],
            "date_of_birth": ["garbage"],
            "mobile_no": ["40601711"],
        },
        schema=dict.fromkeys(("name", "email", "date_of_birth", "mobile_no"), pl.String),
    )
    out = add_derived_columns(df)
    assert out["date_of_birth"][0] is None
    assert out["raw_date_of_birth"][0] == "garbage"


def test_add_derived_columns_preserves_raw_mobile_alongside_normalised():
    df = pl.DataFrame(
        {
            "name": ["Larry Grimes"],
            "email": ["larry@example.com"],
            "date_of_birth": ["14-03-1973"],
            "mobile_no": ["6655 1251"],
        },
        schema=dict.fromkeys(("name", "email", "date_of_birth", "mobile_no"), pl.String),
    )
    out = add_derived_columns(df)
    assert out["mobile_no"][0] == "66551251"
    assert out["raw_mobile_no"][0] == "6655 1251"
