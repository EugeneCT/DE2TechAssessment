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
        "INSERT INTO items (sku, item_name, manufacturer_id, cost, weight_kg) "
        "VALUES ('SKU-VERIFY-UPDATE', 'Verification Widget', 1, 19.99, 0.5);"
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
            "SELECT membership_id, status FROM v_member_profile LIMIT 5;",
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
]


DENIED_CASES = [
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
]


@pytest.mark.parametrize("case", ALLOWED_CASES)
def test_allowed_access(case: AccessCase) -> None:
    assert_allowed(case)


def test_logistics_can_complete_transaction(logistics_transaction: None) -> None:
    assert_allowed(
        AccessCase(
            "logistics_svc",
            "logistics_svc_dev_only",
            "UPDATE transactions SET status = 'completed', completed_at = now() "
            "WHERE transaction_id = 1;",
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
            "(sku, item_name, manufacturer_id, cost, weight_kg) "
            "VALUES ('SKU-VERIFY-001', 'Verification Widget', 1, 19.99, 0.5);",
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


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            AccessCase(
                "logistics_svc",
                "logistics_svc_dev_only",
                "SELECT * FROM zz_verify_future_table;",
            ),
            id="logistics-reads-future-table",
        ),
        pytest.param(
            AccessCase(
                "analytics_svc",
                "analytics_svc_dev_only",
                "SELECT * FROM zz_verify_future_table;",
            ),
            id="analytics-reads-future-table",
        ),
    ],
)
def test_future_table_allowed(future_table: None, case: AccessCase) -> None:
    assert_allowed(case)


def test_sales_cannot_read_future_table(future_table: None) -> None:
    assert_denied(
        AccessCase(
            "sales_svc",
            "sales_svc_dev_only",
            "SELECT * FROM zz_verify_future_table;",
        )
    )
