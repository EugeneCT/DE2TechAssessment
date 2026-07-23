import hashlib

import polars as pl

from membership_pipeline.membership import membership_id, membership_id_expr
from membership_pipeline.transform import formatted_dob_expr, last_name_expr


def test_id_is_last_name_underscore_five_hex_chars():
    assert membership_id("Williamson", "19540310") == "Williamson_2b72a"


def test_hash_matches_sha256_of_the_formatted_birthday():
    expected = hashlib.sha256(b"19540310").hexdigest()[:5]
    assert expected == "2b72a"
    assert membership_id("Anyone", "19540310").endswith(expected)


def test_hash_is_exactly_five_characters():
    _, _, digest = membership_id("Horn", "19740910").partition("_")
    assert len(digest) == 5


def test_different_birthdays_give_different_hashes():
    assert membership_id("Horn", "19740910") != membership_id("Horn", "19740911")


def test_id_collides_for_same_surname_and_birthday():
    """Documented behaviour: membership IDs are not unique.

    Kenneth Williamson and Bethany Williamson -- two distinct real applicants
    in the source data, with birthdays arriving in different raw formats
    (10-03-1954 is DD-MM-YYYY, 1954/03/10 is YYYY/MM/DD) that both resolve to
    1954-03-10 -- both mint Williamson_2b72a. Section 2 must therefore use a
    surrogate primary key.
    """
    df = pl.DataFrame(
        {
            "name": ["Kenneth Williamson", "Bethany Williamson"],
            "date_of_birth": ["10-03-1954", "1954/03/10"],
        },
        schema={"name": pl.String, "date_of_birth": pl.String},
    )
    derived = df.select(
        last_name=last_name_expr(), date_of_birth=formatted_dob_expr()
    )
    (kenneth_last, kenneth_dob), (bethany_last, bethany_dob) = derived.rows()

    # Guard against a vacuous pass: the two applicants must actually be distinct
    # people (different first names) whose raw birthdays were spelled differently.
    assert df["name"].to_list()[0] != df["name"].to_list()[1]
    assert df["date_of_birth"].to_list()[0] != df["date_of_birth"].to_list()[1]

    kenneth_id = membership_id(kenneth_last, kenneth_dob)
    bethany_id = membership_id(bethany_last, bethany_dob)
    assert kenneth_id == bethany_id == "Williamson_2b72a"


def test_expression_matches_the_scalar_function():
    df = pl.DataFrame(
        {"last_name": ["Williamson", "Horn"], "date_of_birth": ["19540310", "19740910"]},
        schema={"last_name": pl.String, "date_of_birth": pl.String},
    )
    got = df.select(membership_id_expr().alias("id"))["id"].to_list()
    assert got == ["Williamson_2b72a", membership_id("Horn", "19740910")]
