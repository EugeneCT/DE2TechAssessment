import polars as pl
import pytest

from membership_pipeline.validate import is_rfc_valid_email, rfc_valid_email_expr


@pytest.mark.parametrize(
    "address",
    ["Kristen_Horn@lin.com", "a.b+tag@sub.example.net", "x@y.co"],
)
def test_well_formed_addresses_pass_rfc_check(address):
    assert is_rfc_valid_email(address) is True


@pytest.mark.parametrize(
    "address",
    ["", "no-at-sign", "two@@ats.com", "trailing@", "@leading.com", "spaces in@x.com"],
)
def test_malformed_addresses_fail_rfc_check(address):
    assert is_rfc_valid_email(address) is False


def test_rfc_expression_matches_the_scalar_function():
    df = pl.DataFrame({"email": ["a@b.com", "broken"]}, schema={"email": pl.String})
    assert df.select(rfc_valid_email_expr().alias("ok"))["ok"].to_list() == [True, False]
