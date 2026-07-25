"""Live PostgreSQL privilege tests for Section 3, Design 1."""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass

import psycopg
import pytest


HOST = os.getenv("DB_HOST", "localhost")
PORT = int(os.getenv("DB_PORT", "5432"))
DATABASE = os.getenv("DB", "sales")
ADMIN_USER = os.getenv("ADMIN_USER", "sales_admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "sales_admin_dev_only")


@dataclass(frozen=True)
class AccessCase:
    role: str
    password: str
    sql: str


def execute_sql(role: str, password: str, sql: str) -> None:
    with psycopg.connect(
        host=HOST,
        port=PORT,
        dbname=DATABASE,
        user=role,
        password=password,
        connect_timeout=5,
        autocommit=True,
    ) as connection:
        connection.execute(sql)


def admin_sql(sql: str) -> None:
    try:
        execute_sql(ADMIN_USER, ADMIN_PASSWORD, sql)
    except psycopg.Error as error:
        pytest.fail(
            f"Admin fixture SQL failed:\n{sql}\n{error}",
            pytrace=False,
        )


def assert_allowed(case: AccessCase) -> None:
    try:
        execute_sql(case.role, case.password, case.sql)
    except psycopg.Error as error:
        pytest.fail(
            f"Expected {case.role} to be allowed, but PostgreSQL refused "
            f"the operation:\n{error}",
            pytrace=False,
        )


def assert_denied(case: AccessCase) -> None:
    try:
        execute_sql(case.role, case.password, case.sql)
    except psycopg.errors.InsufficientPrivilege:
        return
    except psycopg.Error as error:
        pytest.fail(
            "The operation failed for a reason other than insufficient privilege; "
            f"the test rig may be broken:\n{error}",
            pytrace=False,
        )
    pytest.fail(
        f"Privilege leak: expected {case.role} to be denied, but the operation succeeded.",
        pytrace=False,
    )


@pytest.fixture(scope="session", autouse=True)
def running_database() -> None:
    try:
        execute_sql(ADMIN_USER, ADMIN_PASSWORD, "SELECT 1;")
    except psycopg.Error as error:
        pytest.fail(
            f"Cannot connect to PostgreSQL at {HOST}:{PORT}. Start the Section 2 database "
            "with `cd section2_database && docker compose down -v && "
            "docker compose up -d --build --wait`.\n"
            f"{error}",
            pytrace=False,
        )


@pytest.fixture
def logistics_transaction() -> Iterator[None]:
    admin_sql(
        "UPDATE transactions SET status = 'pending', completed_at = NULL "
        "WHERE transaction_id = 1;"
    )
    yield
    admin_sql(
        "UPDATE transactions SET status = 'pending', completed_at = NULL "
        "WHERE transaction_id = 1;"
    )


@pytest.fixture
def sales_item() -> Iterator[None]:
    admin_sql("DELETE FROM items WHERE sku = 'SKU-VERIFY-001';")
    yield
    admin_sql("DELETE FROM items WHERE sku = 'SKU-VERIFY-001';")


@pytest.fixture
def inserted_sales_item() -> Iterator[None]:
    admin_sql("DELETE FROM items WHERE sku = 'SKU-VERIFY-UPDATE';")
    admin_sql(
        "INSERT INTO items (sku, item_name, manufacturer_id, weight_kg) "
        "VALUES ('SKU-VERIFY-UPDATE', 'Verification Widget', 1, 0.5);"
    )
    yield
    admin_sql("DELETE FROM items WHERE sku = 'SKU-VERIFY-UPDATE';")


@pytest.fixture(scope="module")
def future_table() -> Iterator[None]:
    admin_sql("DROP TABLE IF EXISTS zz_verify_future_table;")
    admin_sql("CREATE TABLE zz_verify_future_table (id int, note text);")
    admin_sql(
        "INSERT INTO zz_verify_future_table "
        "VALUES (1, 'created after 04_roles.sql ran');"
    )
    yield
    admin_sql("DROP TABLE IF EXISTS zz_verify_future_table;")


@pytest.fixture(scope="module")
def priceless_item() -> Iterator[None]:
    admin_sql(
        "DELETE FROM item_prices WHERE item_id IN "
        "(SELECT item_id FROM items WHERE sku = 'SKU-VERIFY-PRICE');"
    )
    admin_sql("DELETE FROM items WHERE sku = 'SKU-VERIFY-PRICE';")
    admin_sql(
        "INSERT INTO items (sku, item_name, manufacturer_id, weight_kg) "
        "VALUES ('SKU-VERIFY-PRICE', 'Verify Fixture Item', 1, 1.000);"
    )
    yield
    # FK on item_prices.item_id is ON DELETE RESTRICT: the price row must go
    # before the item.
    admin_sql(
        "DELETE FROM item_prices WHERE item_id IN "
        "(SELECT item_id FROM items WHERE sku = 'SKU-VERIFY-PRICE');"
    )
    admin_sql("DELETE FROM items WHERE sku = 'SKU-VERIFY-PRICE';")


ALLOWED_CASES = [
    pytest.param(
        AccessCase(
            "logistics_svc",
            "logistics_svc_dev_only",
            "SELECT total_items_weight_kg FROM v_transaction_totals "
            "WHERE transaction_id = 1;",
        ),
        id="logistics-reads-total-weight",
    ),
    pytest.param(
        AccessCase(
            "analytics_svc",
            "analytics_svc_dev_only",
            "SELECT member_id, age, status FROM v_member_profile LIMIT 5;",
        ),
        id="analytics-reads-member-profile",
    ),
    pytest.param(
        AccessCase(
            "analytics_svc",
            "analytics_svc_dev_only",
            "SELECT count(*) FROM transactions;",
        ),
        id="analytics-reads-transactions",
    ),
    pytest.param(
        AccessCase(
            "analytics_svc",
            "analytics_svc_dev_only",
            "SELECT count(*) FROM item_prices;",
        ),
        id="analytics-reads-item-prices",
    ),
    pytest.param(
        AccessCase(
            "analytics_svc",
            "analytics_svc_dev_only",
            "SELECT count(*) FROM v_items_current;",
        ),
        id="analytics-reads-v-items-current",
    ),
]


DENIED_CASES = [
    pytest.param(
        AccessCase(
            "logistics_svc",
            "logistics_svc_dev_only",
            "UPDATE transactions SET status = 'cancelled', completed_at = NULL "
            "WHERE transaction_id = 1;",
        ),
        id="logistics-cannot-cancel-transaction",
    ),
    pytest.param(
        AccessCase(
            "logistics_svc",
            "logistics_svc_dev_only",
            "UPDATE transactions SET member_id = member_id + 1 "
            "WHERE transaction_id = 1;",
        ),
        id="logistics-cannot-reassign-member",
    ),
    pytest.param(
        AccessCase(
            "logistics_svc",
            "logistics_svc_dev_only",
            "INSERT INTO transactions (member_id) VALUES (1);",
        ),
        id="logistics-cannot-insert-transaction",
    ),
    pytest.param(
        AccessCase(
            "logistics_svc",
            "logistics_svc_dev_only",
            "DELETE FROM transactions WHERE transaction_id = 1;",
        ),
        id="logistics-cannot-delete-transaction",
    ),
    pytest.param(
        AccessCase(
            "logistics_svc",
            "logistics_svc_dev_only",
            "CREATE TABLE logistics_should_not_exist (id int);",
        ),
        id="logistics-cannot-create-table",
    ),
    pytest.param(
        AccessCase(
            "analytics_svc",
            "analytics_svc_dev_only",
            "UPDATE transactions SET status = 'cancelled' "
            "WHERE transaction_id = 2;",
        ),
        id="analytics-cannot-update-transaction",
    ),
    pytest.param(
        AccessCase(
            "analytics_svc",
            "analytics_svc_dev_only",
            "INSERT INTO transactions (member_id) VALUES (1);",
        ),
        id="analytics-cannot-insert-transaction",
    ),
    pytest.param(
        AccessCase(
            "analytics_svc",
            "analytics_svc_dev_only",
            "DELETE FROM transactions WHERE transaction_id = 2;",
        ),
        id="analytics-cannot-delete-transaction",
    ),
    pytest.param(
        AccessCase(
            "analytics_svc",
            "analytics_svc_dev_only",
            "UPDATE v_member_profile SET status = 'inactive' WHERE member_id = 1;",
        ),
        id="analytics-cannot-update-member-profile",
    ),
    pytest.param(
        AccessCase(
            "analytics_svc",
            "analytics_svc_dev_only",
            "SELECT email FROM members LIMIT 1;",
        ),
        id="analytics-cannot-read-members",
    ),
    pytest.param(
        AccessCase(
            "analytics_svc",
            "analytics_svc_dev_only",
            "CREATE TABLE analytics_should_not_exist (id int);",
        ),
        id="analytics-cannot-create-table",
    ),
    pytest.param(
        AccessCase(
            "sales_svc",
            "sales_svc_dev_only",
            "DELETE FROM items WHERE item_id = 50;",
        ),
        id="sales-cannot-delete-item",
    ),
    pytest.param(
        AccessCase(
            "sales_svc",
            "sales_svc_dev_only",
            "SELECT count(*) FROM transactions;",
        ),
        id="sales-cannot-read-transactions",
    ),
    pytest.param(
        AccessCase(
            "sales_svc",
            "sales_svc_dev_only",
            "UPDATE transactions SET status = 'cancelled' "
            "WHERE transaction_id = 3;",
        ),
        id="sales-cannot-update-transactions",
    ),
    pytest.param(
        AccessCase(
            "sales_svc",
            "sales_svc_dev_only",
            "CREATE TABLE sales_should_not_exist (id int);",
        ),
        id="sales-cannot-create-table",
    ),
    pytest.param(
        AccessCase(
            "logistics_svc",
            "logistics_svc_dev_only",
            "SELECT count(*) FROM item_prices;",
        ),
        id="logistics-cannot-read-item-prices",
    ),
    pytest.param(
        AccessCase(
            "logistics_svc",
            "logistics_svc_dev_only",
            "SELECT count(*) FROM v_items_current;",
        ),
        id="logistics-cannot-read-v-items-current",
    ),
    pytest.param(
        AccessCase(
            "sales_svc",
            "sales_svc_dev_only",
            "SELECT count(*) FROM item_prices;",
        ),
        id="sales-cannot-read-item-prices",
    ),
    pytest.param(
        AccessCase(
            "sales_svc",
            "sales_svc_dev_only",
            "SELECT count(*) FROM v_items_current;",
        ),
        id="sales-cannot-read-v-items-current",
    ),
    pytest.param(
        AccessCase(
            "analytics_svc",
            "analytics_svc_dev_only",
            "INSERT INTO item_prices (item_id, unit_price, valid_period) "
            "SELECT item_id, 1.00, tstzrange('2000-01-01', '2000-02-01', '[)') "
            "FROM items LIMIT 1;",
        ),
        id="analytics-cannot-insert-item-prices",
    ),
    pytest.param(
        AccessCase(
            "analytics_svc",
            "analytics_svc_dev_only",
            "UPDATE item_prices SET unit_price = 1.00;",
        ),
        id="analytics-cannot-update-item-prices",
    ),
]


@pytest.mark.parametrize("case", ALLOWED_CASES)
def test_allowed_access(case: AccessCase) -> None:
    assert_allowed(case)


def test_logistics_can_complete_transaction(logistics_transaction: None) -> None:
    assert_allowed(
        AccessCase(
            "logistics_svc",
            "logistics_svc_dev_only",
            "SELECT complete_transaction(1);",
        )
    )


@pytest.mark.parametrize("case", DENIED_CASES)
def test_denied_access(case: AccessCase) -> None:
    assert_denied(case)


def test_sales_can_insert_item(sales_item: None) -> None:
    assert_allowed(
        AccessCase(
            "sales_svc",
            "sales_svc_dev_only",
            "INSERT INTO items "
            "(sku, item_name, manufacturer_id, weight_kg) "
            "VALUES ('SKU-VERIFY-001', 'Verification Widget', 1, 0.5);",
        )
    )


def test_sales_can_retire_item(inserted_sales_item: None) -> None:
    assert_allowed(
        AccessCase(
            "sales_svc",
            "sales_svc_dev_only",
            "UPDATE items SET is_active = false, discontinued_at = now() "
            "WHERE sku = 'SKU-VERIFY-UPDATE';",
        )
    )


def test_sales_reprice_and_update_denied_for_different_reasons(
    priceless_item: None,
) -> None:
    """Two independent mechanisms enforce one policy on item_prices.

    sales_role holds INSERT but not UPDATE. A second, overlapping interval for
    an item that already has one is therefore denied by the EXCLUDE constraint
    (23P01 exclusion_violation) -- the ACL check passes first -- while a bare
    UPDATE is denied by the grant matrix (42501 insufficient_privilege). Routing
    both through assert_denied (which only recognises InsufficientPrivilege)
    would either misreport the first as a broken test rig or silently accept
    either failure as proof of the other. This test asserts each SQLSTATE
    individually and then asserts the two differ, so it fails if the two
    mechanisms ever collapsed into one.
    """
    assert_allowed(
        AccessCase(
            "sales_svc",
            "sales_svc_dev_only",
            "INSERT INTO item_prices (item_id, unit_price, valid_period) "
            "SELECT item_id, 42.00, tstzrange(NULL, NULL, '[)') "
            "FROM items WHERE sku = 'SKU-VERIFY-PRICE';",
        )
    )

    try:
        execute_sql(
            "sales_svc",
            "sales_svc_dev_only",
            "INSERT INTO item_prices (item_id, unit_price, valid_period) "
            "SELECT item_id, 99.00, tstzrange('2026-01-01', NULL, '[)') "
            "FROM items WHERE sku = 'SKU-VERIFY-PRICE';",
        )
    except psycopg.Error as error:
        reprice_error = error
    else:
        pytest.fail(
            "Privilege/constraint leak: sales_svc inserted a second, "
            "overlapping price interval for an item that already has an "
            "open one.",
            pytrace=False,
        )

    try:
        execute_sql(
            "sales_svc",
            "sales_svc_dev_only",
            "UPDATE item_prices SET unit_price = 1.00;",
        )
    except psycopg.Error as error:
        update_error = error
    else:
        pytest.fail(
            "Privilege leak: sales_svc updated item_prices despite holding "
            "no UPDATE grant.",
            pytrace=False,
        )

    assert reprice_error.sqlstate == "23P01", (
        "Expected the overlapping reprice to be rejected by the EXCLUDE "
        "constraint (exclusion_violation, 23P01); got "
        f"{type(reprice_error).__name__} ({reprice_error.sqlstate}) instead:\n"
        f"{reprice_error}"
    )
    assert update_error.sqlstate == "42501", (
        "Expected the UPDATE to be rejected by the grant matrix "
        "(insufficient_privilege, 42501); got "
        f"{type(update_error).__name__} ({update_error.sqlstate}) instead:\n"
        f"{update_error}"
    )
    assert reprice_error.sqlstate != update_error.sqlstate, (
        "The two-layer defence collapsed: the reprice denial and the UPDATE "
        "denial must fail for different reasons, not the same SQLSTATE."
    )


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            AccessCase(
                "logistics_svc",
                "logistics_svc_dev_only",
                "SELECT * FROM zz_verify_future_table;",
            ),
            id="logistics-cannot-read-future-table",
        ),
        pytest.param(
            AccessCase(
                "analytics_svc",
                "analytics_svc_dev_only",
                "SELECT * FROM zz_verify_future_table;",
            ),
            id="analytics-cannot-read-future-table",
        ),
    ],
)
def test_future_table_denied(future_table: None, case: AccessCase) -> None:
    assert_denied(case)


def test_sales_cannot_read_future_table(future_table: None) -> None:
    assert_denied(
        AccessCase(
            "sales_svc",
            "sales_svc_dev_only",
            "SELECT * FROM zz_verify_future_table;",
        )
    )
