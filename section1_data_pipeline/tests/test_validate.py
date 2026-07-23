import polars as pl
import pytest

from membership_pipeline.validate import (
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
