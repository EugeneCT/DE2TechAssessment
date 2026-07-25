-- Section 3, Design 1 -- role-based access strategy for the Section 2 sales database.
--
-- Design decisions are recorded in /assumptions.md ("Section 3 -- design decisions",
-- entries S3.1-S3.7). This file implements them; it does not re-argue them. Full
-- reasoning, the grant matrix, and the proof are in
-- section3_system_design/design1_database_access/README.md -- read that alongside this
-- file for "why", not just "what".
--
-- Runs after the seed (lexical order 04_ after 01_/02_/03_), as sales_admin -- the
-- POSTGRES_USER the entrypoint creates and the owner of every object created so far.
-- That matters below: ALTER DEFAULT PRIVILEGES is per-grantor, and sales_admin is the
-- role that will create future tables too.

BEGIN;

-- =============================================================================
-- Group roles (NOLOGIN) hold every grant; login roles inherit by membership
-- (S3.1). One representative service-account login role per team -- a real
-- deployment would have several people/services IN ROLE the same group role.
-- Revoking a person later is `REVOKE logistics_role FROM some_login_role;`, never
-- an edit to a GRANT statement -- the grant matrix stays the single source of truth.
-- Passwords are dev-only placeholders, same convention as the Dockerfile's
-- sales_admin_dev_only -- override for anything beyond a local demo.
-- =============================================================================
CREATE ROLE logistics_role NOLOGIN;
CREATE ROLE analytics_role NOLOGIN;
CREATE ROLE sales_role NOLOGIN;

CREATE ROLE logistics_svc LOGIN PASSWORD 'logistics_svc_dev_only' IN ROLE logistics_role;
CREATE ROLE analytics_svc LOGIN PASSWORD 'analytics_svc_dev_only' IN ROLE analytics_role;
CREATE ROLE sales_svc     LOGIN PASSWORD 'sales_svc_dev_only'     IN ROLE sales_role;

-- =============================================================================
-- Lock the schema and database down first, before anything is granted back.
-- Every Postgres database ships PUBLIC with CONNECT on the database and (pre-15)
-- CREATE + USAGE on the public schema -- privileges nobody on this project ever
-- decided to hand out. This is the part of a grant strategy that is usually
-- missing, per S3.5.
-- =============================================================================
REVOKE ALL ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON DATABASE sales FROM PUBLIC;

-- Explicit opt-in per team, not a default. USAGE ON SCHEMA is required for the
-- SELECT/INSERT/UPDATE grants below to be reachable at all -- without it every one
-- of them is a dead grant ("permission denied for schema public" before Postgres
-- even checks the table-level privilege).
GRANT CONNECT ON DATABASE sales TO logistics_role, analytics_role, sales_role;
GRANT USAGE ON SCHEMA public TO logistics_role, analytics_role, sales_role;

-- None of the three roles gets CREATE on the schema -- ad hoc tables from any of
-- them would sit outside this whole scheme by construction. Verified in
-- tests/test_access.py: every one of the three service accounts is refused
-- "CREATE TABLE ... " with "permission denied for schema public".

-- =============================================================================
-- Analytics' reduced-disclosure membership view (S3.3). Created before it is
-- granted on. Withholds every direct contact detail and the raw date of birth:
-- email, mobile_no and date_of_birth are deliberately not selected, and neither
-- first_name nor last_name is selected either.
--
-- Instead of date_of_birth the view exposes AGE in completed years, computed as
-- of a fixed as-of date (2026-07-23, the members' joined_at / seed anchor). It
-- is deliberately not age(now(), ...): a now()-based age would make this view
-- non-deterministic, returning different numbers each day it is queried. A fixed
-- reference keeps the view reproducible and lets an analyst band by age group
-- without ever seeing a birthday.
--
-- No direct identifier is exposed. first_name and last_name are not selected,
-- and membership_id is not selected either -- deliberately, because it is
-- <last_name>_<hash> by the brief's construction, so exposing it would leak the
-- surname. With it gone, no column in this view carries a name, and the surname
-- is not recoverable from anything the view returns.
--
-- What remains is member_id (a pseudonymous surrogate that maps back to a person
-- only through the members base table, which Analytics cannot read) plus age and
-- status. member_id and age are quasi-identifiers, so this is strong
-- pseudonymisation, still short of formal anonymisation -- the view is therefore
-- NOT claimed as "PII-free". But no direct identifier, and specifically no name,
-- leaves it. Analytics joins to transactions on member_id, so dropping
-- membership_id costs nothing operationally.
--
-- Analytics gets no privilege of any kind on the members base table itself: the
-- view is the *only* path to membership data, not a convenience alongside it.
-- =============================================================================
CREATE VIEW v_member_profile AS
SELECT
    member_id,
    EXTRACT(YEAR FROM age(DATE '2026-07-23', date_of_birth))::int AS age,
    above_18,
    status,
    joined_at
FROM members;

COMMENT ON VIEW v_member_profile IS
    'Reduced-disclosure membership view for Analytics (S3.3, brief: "membership '
    'status"). Exposes no direct identifier: no name, no email, no mobile_no, no '
    'raw date_of_birth, and not membership_id (which is <last_name>_<hash> and '
    'would leak the surname). Gives age in completed years as of a fixed date '
    '(2026-07-23) for age-group analysis. member_id and age remain '
    'quasi-identifiers, so this is pseudonymisation, not formal anonymity.';

-- =============================================================================
-- Logistics
-- Brief: "Get the sales details (in particular the weight of the total items
-- bought); Update the table for completed transactions."
-- =============================================================================

-- Read access to every sales table (not members -- Logistics has no stated need
-- for member PII) plus the totals view, which is where "weight of total items
-- bought" actually lives (v_transaction_totals.total_items_weight_kg).
GRANT SELECT ON manufacturers, items, transactions, transaction_items TO logistics_role;
GRANT SELECT ON v_transaction_totals TO logistics_role;

-- A purpose-specific function is narrower than column-level UPDATE. A column
-- grant would also allow Logistics to cancel, refund or reopen transactions.
-- This interface permits exactly one transition: pending -> completed.
CREATE FUNCTION complete_transaction(p_transaction_id BIGINT)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
BEGIN
    UPDATE public.transactions
       SET status = 'completed',
           completed_at = clock_timestamp()
     WHERE transaction_id = p_transaction_id
       AND status = 'pending';
    RETURN FOUND;
END;
$$;

REVOKE ALL ON FUNCTION complete_transaction(BIGINT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION complete_transaction(BIGINT) TO logistics_role;

-- No direct UPDATE, INSERT or DELETE on transactions: Logistics services
-- existing orders only through the completion interface above.

-- =============================================================================
-- Analytics
-- Brief: "Perform analysis on the sales and membership status; should not be
-- able to perform updates on any tables."
-- =============================================================================

-- Same sales-table read access as Logistics -- sales analysis needs the same
-- data, and none of it identifies a person.
GRANT SELECT ON manufacturers, items, transactions, transaction_items TO analytics_role;
GRANT SELECT ON v_transaction_totals TO analytics_role;

-- Membership status via the reduced-disclosure view only (S3.3) -- see the view's
-- definition and comment above. No GRANT of any kind exists on members itself
-- for analytics_role; tests/test_access.py proves the resulting "permission denied".
GRANT SELECT ON v_member_profile TO analytics_role;

-- Deliberately no INSERT/UPDATE/DELETE grant anywhere for analytics_role: the
-- brief's "should not be able to perform updates on any tables" is satisfied by
-- omission, not by a table-specific REVOKE.

-- =============================================================================
-- Sales
-- Brief: "Update database with new items; Remove old items from database."
-- =============================================================================

GRANT INSERT ON items TO sales_role;
-- No GRANT on the items_item_id_seq (or any sequence) is needed for this INSERT:
-- item_id is GENERATED ALWAYS AS IDENTITY, and Postgres generates identity values
-- internally without checking sequence privileges on the inserting role -- unlike
-- a hand-rolled serial + nextval(), which would need explicit sequence USAGE.
-- Verified directly: an INSERT as a role holding only table-level INSERT
-- succeeded with no sequence grant at all. Matches the "sequences: only grant
-- USAGE where a role actually inserts" instruction -- here that grant is a no-op
-- Postgres doesn't require, so it is correctly absent rather than added as a
-- superstition.

-- UPDATE (is_active, discontinued_at) is the "remove old items" mechanism
-- (S3.4). A hard DELETE is deliberately not granted: items.item_id is
-- REFERENCES ... ON DELETE RESTRICT from transaction_items (01_schema.sql), and
-- the seed retires 10 items that all still carry historical line items -- DELETE
-- would fail with a foreign-key violation for every item Sales actually needs to
-- retire. Soft delete is the only mechanism that works, so it is the only one
-- granted.
GRANT UPDATE (is_active, discontinued_at) ON items TO sales_role;

-- Column-level SELECT, granted for a non-obvious reason: Postgres requires
-- SELECT privilege on any column *read* by an UPDATE's WHERE clause, separately
-- from UPDATE privilege on the columns being *written*. Verified directly: with
-- only the INSERT and column UPDATE grants above, `UPDATE items SET is_active =
-- false WHERE sku = '...'` failed with "permission denied for table items" until
-- this grant was added. The column list is kept to what locating and retiring an
-- item needs -- item_id/sku/item_name to find the row, is_active/discontinued_at
-- to check its current state -- deliberately excluding weight_kg and
-- manufacturer_id, which Sales' "remove old items" duty never needs to read.
GRANT SELECT (item_id, sku, item_name, is_active, discontinued_at)
    ON items TO sales_role;

-- No privilege of any kind on manufacturers, transactions or transaction_items:
-- Sales' stated needs are entirely scoped to the catalogue (items).

-- =============================================================================
-- item_prices and v_items_current
-- =============================================================================

-- Sales must be able to price a new item: with no cost column on items, an
-- unpriced item is not sellable, so INSERT here is part of "update database with
-- new items" rather than an extension of it.
--
-- INSERT without SELECT, deliberately: an INSERT has no WHERE clause to read, so
-- unlike the items UPDATE above (which needed a column-level SELECT to evaluate
-- its WHERE), no read privilege is required here.
--
-- No UPDATE and no DELETE. Combined with the EXCLUDE constraint in 01_schema.sql,
-- this makes prices write-once without relying on withholding a privilege:
-- sales_role holds INSERT (above), so a repricing attempt passes the ACL check
-- every time -- Postgres evaluates privileges before it evaluates constraints,
-- not the other way round -- and is stopped instead by the exclusion constraint
-- itself, which rejects the second overlapping interval with 23P01. The brief
-- names no pricing function among its three teams, so repricing is an owner
-- operation and is left out of the role model entirely.
GRANT INSERT ON item_prices TO sales_role;

-- Analytics reads price history -- this is the table's whole purpose.
GRANT SELECT ON item_prices TO analytics_role;
GRANT SELECT ON v_items_current TO analytics_role;

-- Logistics gets nothing here, and this is a deliberate exception to the default
-- privileges set further down this file. Their stated need is "the weight of the
-- total items bought"; weight is on items, which they already read. Price is not
-- weight, so the least-privilege position is to withhold it -- including through
-- v_items_current, which would otherwise expose it. Both item_prices and
-- v_items_current are created in 01_schema.sql, before this file runs, so neither
-- is a "future" table -- the ALTER DEFAULT PRIVILEGES block below (whose ON
-- TABLES clause also covers views) never reaches either object. The omission
-- above is what makes the denial real: no GRANT of any kind exists for
-- logistics_role on either object.

-- =============================================================================
-- Future objects are denied by default. Automatically granting every new table
-- to broad-read roles would leak a future sensitive table before anyone reviewed
-- its purpose. Migrations must add explicit grants or expose a reviewed view.

-- =============================================================================
-- Row-level security: considered, not used (S3.6). No requirement in the brief
-- partitions rows by team -- all three teams need to see all rows (or all rows
-- of the tables they can see at all) and differ only in which columns and verbs
-- they get, which GRANT/REVOKE already expresses completely. Adding RLS policies
-- here would be policy surface enforcing nothing; recorded so the absence reads
-- as a decision, not an oversight.
-- =============================================================================

COMMIT;
