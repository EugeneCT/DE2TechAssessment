import hashlib

import polars as pl

from membership_pipeline.membership import membership_id, membership_id_expr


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

    Kenneth Williamson and Bethany Williamson both mint Williamson_2b72a.
    Section 2 must therefore use a surrogate primary key.
    """
    assert membership_id("Williamson", "19540310") == membership_id("Williamson", "19540310")


def test_expression_matches_the_scalar_function():
    df = pl.DataFrame(
        {"last_name": ["Williamson", "Horn"], "date_of_birth": ["19540310", "19740910"]},
        schema={"last_name": pl.String, "date_of_birth": pl.String},
    )
    got = df.select(membership_id_expr().alias("id"))["id"].to_list()
    assert got == ["Williamson_2b72a", membership_id("Horn", "19740910")]
