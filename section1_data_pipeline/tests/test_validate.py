import polars as pl
import pytest

from membership_pipeline.transform import add_derived_columns
from membership_pipeline.validate import (
    REASON_CODES,
    add_rejection_reasons,
    domain_allowed_expr,
    is_rfc_valid_email,
    rfc_valid_email_expr,
)


def allowed(address: str, policy: str) -> bool:
    df = pl.DataFrame({"email": [address]}, schema={"email": pl.String})
    return df.select(domain_allowed_expr(policy).alias("ok")).item()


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


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("Kristen_Horn@lin.com", True),
        ("Tony_Shepherd@petersen.com", True),
        ("someone@example.net", True),
        ("William_Dixon@woodward-fuller.biz", False),
        ("Sandra_Williamson@dixon.info", False),
        ("someone@example.org", False),
    ],
)
def test_tld_policy_accepts_only_com_and_net(address, expected):
    assert allowed(address, "tld") is expected


def test_tld_policy_is_case_insensitive():
    assert allowed("SOMEONE@EXAMPLE.COM", "tld") is True


@pytest.mark.parametrize(
    "address",
    [
        # Contains ".com" as a substring but ends in a disallowed TLD -- a
        # regression from suffix matching to substring matching would wrongly
        # accept these.
        "someone@example.com.org",
        "someone@my.commerce.info",
        "someone@host.netlify.biz",
        # No ".com"/".net" substring at all, just a leading "com." label.
        # Kept alongside the substring cases above since it pins a different,
        # also-valid property of the domain.
        "someone@com.example.org",
    ],
)
def test_tld_policy_rejects_domains_containing_but_not_ending_in_the_tld(address):
    assert allowed(address, "tld") is False


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("someone@emailprovider.com", True),
        ("someone@emailprovider.net", True),
        ("someone@lin.com", False),
        ("someone@notemailprovider.com", False),
    ],
)
def test_literal_policy_matches_the_briefs_wording(address, expected):
    assert allowed(address, "literal") is expected


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("someone@gmail.com", True),
        ("someone@hotmail.com", True),
        ("someone@lin.com", False),
        ("someone@smith.com", False),
    ],
)
def test_provider_allowlist_policy(address, expected):
    assert allowed(address, "provider_allowlist") is expected


def test_unknown_policy_raises():
    with pytest.raises(ValueError, match="daydreaming"):
        domain_allowed_expr("daydreaming")


RAW_COLUMNS = ("name", "email", "date_of_birth", "mobile_no")


def reasons_for(name="Ada Lovelace", email="Ada_Lovelace@lin.com",
                dob="1815-12-10", mobile="66551251", policy="tld") -> str:
    df = pl.DataFrame(
        {"name": [name], "email": [email], "date_of_birth": [dob], "mobile_no": [mobile]},
        schema={c: pl.String for c in RAW_COLUMNS},
    )
    out = add_rejection_reasons(add_derived_columns(df), policy)
    return out["rejection_reasons"][0]


def test_fully_valid_row_has_no_reasons():
    assert reasons_for() == ""


def test_missing_name_is_rejected():
    assert reasons_for(name="   ") == "missing_name"


def test_null_name_is_rejected():
    assert reasons_for(name=None) == "missing_name"


def test_unparseable_dob_is_rejected():
    """Reported alongside not_above_18, since an unknown birthday is not provably over 18."""
    assert reasons_for(dob="garbage") == "dob_unparseable;not_above_18"


def test_short_mobile_is_rejected():
    assert reasons_for(mobile="737931") == "mobile_not_8_digits"


def test_spaced_eight_digit_mobile_is_accepted():
    assert reasons_for(mobile="6655 1251") == ""


def test_under_18_is_rejected():
    assert reasons_for(dob="2004-01-01") == "not_above_18"


def test_disallowed_domain_is_rejected():
    assert reasons_for(email="William_Dixon@woodward-fuller.biz") == "email_domain_not_allowed"


def test_malformed_email_reports_both_email_reasons():
    assert reasons_for(email="broken") == "email_invalid_format;email_domain_not_allowed"


def test_multiple_failures_accumulate_in_declared_order():
    assert reasons_for(name="  ", mobile="123", dob="2010-05-05") == (
        "missing_name;mobile_not_8_digits;not_above_18"
    )


def test_reason_codes_are_the_documented_six():
    assert REASON_CODES == (
        "missing_name",
        "dob_unparseable",
        "mobile_not_8_digits",
        "not_above_18",
        "email_invalid_format",
        "email_domain_not_allowed",
    )
