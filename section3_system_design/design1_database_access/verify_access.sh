#!/usr/bin/env bash
# Section 3, Design 1 -- proof that the roles in section2_database/initdb/04_roles.sql
# actually enforce what the design claims, against a real running container.
#
# Connects as each of the three service-account login roles (logistics_svc,
# analytics_svc, sales_svc) and exercises both the permitted and the forbidden
# operations listed in the brief and in assumptions.md S3.1-S3.7. Every "forbidden"
# case captures the real Postgres error text -- nothing here is asserted from reading
# the DDL, only from executing it.
#
# Usage:
#   cd section2_database && docker compose down -v && docker compose up -d --build
#   # wait for the SECOND "database system is ready to accept connections" log line
#   # (see section2_database/README.md -- pg_isready alone is not a reliable signal)
#   ../section3_system_design/design1_database_access/verify_access.sh
#
# Exit status is 0 iff every case behaved as designed; non-zero if anything is
# unexpected (including an unexpected SUCCESS, i.e. a privilege leak).

set -uo pipefail

CONTAINER="${CONTAINER:-section2_database-db-1}"
DB="${DB:-sales}"
ADMIN_USER="${ADMIN_USER:-sales_admin}"
ADMIN_PASSWORD="${ADMIN_PASSWORD:-sales_admin_dev_only}"

PASS=0
FAIL=0

hr() { printf '%s\n' "----------------------------------------------------------------------"; }
section() { echo; hr; echo "== $1 =="; hr; }

# Run one statement as a given role/password inside the container. Prints the
# combined stdout+stderr; the caller inspects the exit status.
psql_as() {
    local role="$1" password="$2" sql="$3"
    docker exec -e PGPASSWORD="$password" "$CONTAINER" \
        psql -U "$role" -d "$DB" -X -q -c "$sql" 2>&1
}

# Setup/fixture statements run as the DB owner. Aborts the whole script on
# failure -- a fixture that can't be created is a broken test rig, not a finding.
admin_sql() {
    local sql="$1"
    local out status
    out=$(docker exec -e PGPASSWORD="$ADMIN_PASSWORD" "$CONTAINER" \
        psql -U "$ADMIN_USER" -d "$DB" -X -q -v ON_ERROR_STOP=1 -c "$sql" 2>&1)
    status=$?
    if [ "$status" -ne 0 ]; then
        echo "FIXTURE SETUP FAILED: $sql"
        echo "$out"
        exit 2
    fi
}

expect_success() {
    local label="$1" role="$2" password="$3" sql="$4"
    local out status
    out=$(psql_as "$role" "$password" "$sql")
    status=$?
    if [ "$status" -eq 0 ]; then
        echo "[PASS] $label"
        PASS=$((PASS + 1))
    else
        echo "[FAIL] $label -- expected success, got an error instead:"
        echo "$out" | sed 's/^/         /'
        FAIL=$((FAIL + 1))
    fi
}

expect_failure() {
    local label="$1" role="$2" password="$3" sql="$4"
    local out status
    out=$(psql_as "$role" "$password" "$sql")
    status=$?
    if [ "$status" -ne 0 ]; then
        echo "[PASS] $label -- correctly denied"
        echo "$out" | grep -i '^ERROR' | sed 's/^/         /'
        PASS=$((PASS + 1))
    else
        echo "[FAIL] $label -- expected denial, but it SUCCEEDED (privilege leak):"
        echo "$out" | sed 's/^/         /'
        FAIL=$((FAIL + 1))
    fi
}

echo "Section 3 / Design 1 -- access strategy verification"
echo "Container: $CONTAINER   Database: $DB   $(date -u +%Y-%m-%dT%H:%M:%SZ)"

if ! docker exec "$CONTAINER" true >/dev/null 2>&1; then
    echo "Container '$CONTAINER' is not running. Bring it up first:"
    echo "  cd section2_database && docker compose down -v && docker compose up -d --build"
    exit 2
fi

# =============================================================================
# Logistics
# =============================================================================
section "Logistics -- permitted"

expect_success \
    "Logistics SELECTs total weight from v_transaction_totals" \
    logistics_svc logistics_svc_dev_only \
    "SELECT total_items_weight_kg FROM v_transaction_totals WHERE transaction_id = 1;"

expect_success \
    "Logistics updates a transaction's status and completed_at" \
    logistics_svc logistics_svc_dev_only \
    "UPDATE transactions SET status = 'completed', completed_at = now() WHERE transaction_id = 1;"

section "Logistics -- forbidden"

expect_failure \
    "Logistics updates transactions.member_id (column not granted)" \
    logistics_svc logistics_svc_dev_only \
    "UPDATE transactions SET member_id = member_id + 1 WHERE transaction_id = 1;"

expect_failure \
    "Logistics inserts into transactions" \
    logistics_svc logistics_svc_dev_only \
    "INSERT INTO transactions (member_id) VALUES (1);"

expect_failure \
    "Logistics deletes from transactions" \
    logistics_svc logistics_svc_dev_only \
    "DELETE FROM transactions WHERE transaction_id = 1;"

expect_failure \
    "Logistics creates a table in public" \
    logistics_svc logistics_svc_dev_only \
    "CREATE TABLE logistics_should_not_exist (id int);"

# =============================================================================
# Analytics
# =============================================================================
section "Analytics -- permitted"

expect_success \
    "Analytics SELECTs from the membership-status view (v_member_profile)" \
    analytics_svc analytics_svc_dev_only \
    "SELECT membership_id, status FROM v_member_profile LIMIT 5;"

expect_success \
    "Analytics SELECTs from sales data (transactions)" \
    analytics_svc analytics_svc_dev_only \
    "SELECT count(*) FROM transactions;"

section "Analytics -- forbidden"

expect_failure \
    "Analytics UPDATEs a transaction (should not update any table)" \
    analytics_svc analytics_svc_dev_only \
    "UPDATE transactions SET status = 'cancelled' WHERE transaction_id = 2;"

expect_failure \
    "Analytics INSERTs into transactions (read-only, no writes)" \
    analytics_svc analytics_svc_dev_only \
    "INSERT INTO transactions (member_id) VALUES (1);"

expect_failure \
    "Analytics DELETEs from transactions (read-only, no writes)" \
    analytics_svc analytics_svc_dev_only \
    "DELETE FROM transactions WHERE transaction_id = 2;"

expect_failure \
    "Analytics UPDATEs the membership-status view" \
    analytics_svc analytics_svc_dev_only \
    "UPDATE v_member_profile SET status = 'inactive' WHERE member_id = 1;"

expect_failure \
    "Analytics SELECTs directly from members (PII)" \
    analytics_svc analytics_svc_dev_only \
    "SELECT email FROM members LIMIT 1;"

expect_failure \
    "Analytics creates a table in public" \
    analytics_svc analytics_svc_dev_only \
    "CREATE TABLE analytics_should_not_exist (id int);"

# =============================================================================
# Sales
# =============================================================================
section "Sales -- permitted"

# Idempotent fixture: previous runs of this script may have left the demo SKU
# behind. Cleaned up as the owner, since sales_role has no DELETE on items.
admin_sql "DELETE FROM items WHERE sku = 'SKU-VERIFY-001';"

expect_success \
    "Sales inserts a new item" \
    sales_svc sales_svc_dev_only \
    "INSERT INTO items (sku, item_name, manufacturer_id, cost, weight_kg) VALUES ('SKU-VERIFY-001', 'Verification Widget', 1, 19.99, 0.5);"

expect_success \
    "Sales retires the item it just inserted (is_active = false)" \
    sales_svc sales_svc_dev_only \
    "UPDATE items SET is_active = false, discontinued_at = now() WHERE sku = 'SKU-VERIFY-001';"

section "Sales -- forbidden"

expect_failure \
    "Sales DELETEs an item that has line items (item_id 50, 10 such items in the seed)" \
    sales_svc sales_svc_dev_only \
    "DELETE FROM items WHERE item_id = 50;"

expect_failure \
    "Sales reads transactions" \
    sales_svc sales_svc_dev_only \
    "SELECT count(*) FROM transactions;"

expect_failure \
    "Sales writes transactions" \
    sales_svc sales_svc_dev_only \
    "UPDATE transactions SET status = 'cancelled' WHERE transaction_id = 3;"

expect_failure \
    "Sales creates a table in public" \
    sales_svc sales_svc_dev_only \
    "CREATE TABLE sales_should_not_exist (id int);"

# =============================================================================
# ALTER DEFAULT PRIVILEGES -- a table created after the grants exist should
# already be readable by the two broad-read roles, with no extra GRANT.
# =============================================================================
section "Default privileges on future tables"

admin_sql "DROP TABLE IF EXISTS zz_verify_future_table;"
admin_sql "CREATE TABLE zz_verify_future_table (id int, note text);"
admin_sql "INSERT INTO zz_verify_future_table VALUES (1, 'created after 04_roles.sql ran');"

expect_success \
    "Logistics reads a table created after the grants, with no extra GRANT" \
    logistics_svc logistics_svc_dev_only \
    "SELECT * FROM zz_verify_future_table;"

expect_success \
    "Analytics reads a table created after the grants, with no extra GRANT" \
    analytics_svc analytics_svc_dev_only \
    "SELECT * FROM zz_verify_future_table;"

expect_failure \
    "Sales does NOT get default SELECT on future tables (out of scope for Sales)" \
    sales_svc sales_svc_dev_only \
    "SELECT * FROM zz_verify_future_table;"

admin_sql "DROP TABLE zz_verify_future_table;"

# =============================================================================
# Summary
# =============================================================================
section "Summary"
echo "PASS: $PASS   FAIL: $FAIL"
if [ "$FAIL" -eq 0 ]; then
    echo "All cases behaved as designed."
    exit 0
else
    echo "One or more cases behaved UNEXPECTEDLY -- see [FAIL] lines above."
    exit 1
fi
