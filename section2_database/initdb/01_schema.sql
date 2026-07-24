-- Section 2 — sales database schema.
--
-- Design decisions are recorded in /assumptions.md (section "Section 2 — proposed, not
-- yet built", entries S2.1-S2.13). This file implements them; it does not re-argue them.
-- Two are worth having in front of you while reading the DDL below:
--
--   * membership_id (on members) is NOT unique. The brief's ID format
--     <last_name>_<sha256(YYYYMMDD)[:5]> collides whenever two members share a surname
--     and a birthday -- confirmed in Section 1's data (Williamson_2b72a, 705 distinct
--     IDs across 706 members). member_id is the surrogate primary key; membership_id is
--     a natural-but-non-unique business attribute, indexed but not constrained unique.
--
--   * unit_price / unit_weight_kg on transaction_items are snapshotted at time of sale,
--     not looked up live. Catalogue price lives in item_prices and changes over time;
--     without the snapshot, "top 10 members by spending" would reprice every past order
--     at whatever the item costs today.

BEGIN;

-- Required for the EXCLUDE constraint on item_prices below: GiST does not index a
-- plain equality on bigint without it. Ships with the official postgres:16 image, so
-- no Dockerfile change is needed -- verified by listing
-- /usr/share/postgresql/16/extension/.
CREATE EXTENSION IF NOT EXISTS btree_gist;

-- ---------------------------------------------------------------------------
-- manufacturers
-- ---------------------------------------------------------------------------
CREATE TABLE manufacturers (
    manufacturer_id  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    manufacturer_name TEXT NOT NULL UNIQUE,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- members
-- Loaded from Section 1's successful-applications output (706 rows). See
-- assumptions.md S2.1, S2.6, S2.10, S2.11.
-- ---------------------------------------------------------------------------
CREATE TABLE members (
    member_id      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- Deliberately NOT unique -- see file header and assumptions.md A6 / S2.1.
    membership_id  TEXT NOT NULL,
    first_name     TEXT NOT NULL,
    last_name      TEXT NOT NULL,
    email          TEXT NOT NULL UNIQUE,
    date_of_birth  DATE NOT NULL,
    mobile_no      TEXT NOT NULL CHECK (mobile_no ~ '^[0-9]{8}$'),
    above_18       BOOLEAN NOT NULL,
    -- TEXT + CHECK rather than a Postgres ENUM: widening the allowed set (e.g. adding
    -- a 'rejected' status per assumptions.md S2.11) is one ALTER TABLE ... CHECK
    -- statement, not a type migration that touches every column using the enum.
    status         TEXT NOT NULL DEFAULT 'active'
                       CHECK (status IN ('active', 'inactive', 'suspended')),
    joined_at      TIMESTAMPTZ NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- items
-- sku is the catalogue natural key (assumptions.md S2.13): it is what lets
-- legitimate pack-size / colour variants share an item_name without colliding.
-- ---------------------------------------------------------------------------
CREATE TABLE items (
    item_id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sku              TEXT NOT NULL UNIQUE,
    item_name        TEXT NOT NULL,
    manufacturer_id  BIGINT NOT NULL REFERENCES manufacturers (manufacturer_id)
                         ON DELETE RESTRICT,
    weight_kg        NUMERIC(10, 3) NOT NULL CHECK (weight_kg > 0),
    -- Soft-delete flag: Section 3 lets the Sales team "remove old items", but a hard
    -- delete would orphan every historical transaction_items row that references it
    -- (and items.item_id is ON DELETE RESTRICT downstream, so a hard delete of a
    -- referenced item is rejected by the database regardless).
    is_active        BOOLEAN NOT NULL DEFAULT TRUE,
    discontinued_at  TIMESTAMPTZ NULL,
    -- Exactly two valid states: active with no retirement timestamp, or inactive
    -- with one. The weaker `is_active OR discontinued_at IS NOT NULL` would
    -- incorrectly allow an active item to carry a discontinuation timestamp.
    CHECK (
        (is_active AND discontinued_at IS NULL)
        OR
        (NOT is_active AND discontinued_at IS NOT NULL)
    )
    -- No UNIQUE (item_name, manufacturer_id): sku already carries identity, and this
    -- constraint would block legitimate variants (e.g. two pack sizes of one product
    -- from the same manufacturer) that legitimately share a name.
);

-- ---------------------------------------------------------------------------
-- item_prices
-- What an item sold for, and when. This is the sole source of truth for
-- catalogue price: items carries no cost column, so the current price and the
-- price history cannot disagree. See assumptions.md S2.23.
--
-- valid_period is a range rather than a valid_from/valid_to pair so that the
-- EXCLUDE constraint below can make overlapping history *unrepresentable*,
-- instead of merely checkable. The first interval for an item is unbounded
-- below; the current interval is unbounded above, which is what v_items_current
-- selects on.
-- ---------------------------------------------------------------------------
CREATE TABLE item_prices (
    item_price_id  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    item_id        BIGINT NOT NULL REFERENCES items (item_id) ON DELETE RESTRICT,
    unit_price     NUMERIC(12, 2) NOT NULL CHECK (unit_price >= 0),
    valid_period   TSTZRANGE NOT NULL,
    -- An empty range overlaps nothing, so it would slip past the EXCLUDE below
    -- while pricing exactly zero instants. Reject it.
    CHECK (NOT isempty(valid_period)),
    -- Two prices for one item can never be in force at the same instant. This is
    -- also what makes repricing impossible for a role holding only INSERT: the
    -- open interval overlaps every future interval, so the INSERT is rejected
    -- with 23P01. See 04_roles.sql and assumptions.md S2.24.
    EXCLUDE USING gist (item_id WITH =, valid_period WITH &&)
);

-- ---------------------------------------------------------------------------
-- transactions
-- ---------------------------------------------------------------------------
CREATE TABLE transactions (
    transaction_id  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    member_id       BIGINT NOT NULL REFERENCES members (member_id) ON DELETE RESTRICT,
    status          TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'completed', 'cancelled', 'refunded')),
    transacted_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at    TIMESTAMPTZ NULL,
    -- A refunded transaction was completed before it was refunded, so it retains
    -- its completion timestamp. Pending and cancelled transactions never completed.
    CHECK ((status IN ('completed', 'refunded')) = (completed_at IS NOT NULL))
);

-- ---------------------------------------------------------------------------
-- transaction_items
-- Line items. unit_price / unit_weight_kg are snapshotted at time of sale -- see
-- file header and assumptions.md S2.4.
-- ---------------------------------------------------------------------------
CREATE TABLE transaction_items (
    transaction_item_id  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    transaction_id       BIGINT NOT NULL REFERENCES transactions (transaction_id)
                              ON DELETE CASCADE,
    -- RESTRICT (not CASCADE, not SET NULL): an item that has ever been sold cannot be
    -- hard-deleted while a line item still references it. This is what makes Section
    -- 3's "Sales removes old items" a soft delete (items.is_active) rather than a
    -- data-loss event for historical orders.
    item_id               BIGINT NOT NULL REFERENCES items (item_id) ON DELETE RESTRICT,
    quantity              INT NOT NULL CHECK (quantity > 0),
    unit_price            NUMERIC(12, 2) NOT NULL CHECK (unit_price >= 0),
    unit_weight_kg        NUMERIC(10, 3) NOT NULL CHECK (unit_weight_kg > 0),
    line_price            NUMERIC(14, 2) GENERATED ALWAYS AS (quantity * unit_price) STORED,
    line_weight_kg        NUMERIC(13, 3) GENERATED ALWAYS AS (quantity * unit_weight_kg) STORED,
    -- One line per (transaction, item): a repeat purchase of the same item in the same
    -- order increases quantity on the existing line rather than adding a second line.
    -- This UNIQUE constraint also gives transaction_id a leading index for free, so no
    -- separate plain index on transaction_id is created below.
    UNIQUE (transaction_id, item_id)
);

-- ---------------------------------------------------------------------------
-- v_transaction_totals
-- The brief states a transaction contains: Membership ID, Items bought, Total
-- items price, Total items weight. This view is where all four are visible at
-- once, so it is the object that answers the brief's description of a
-- transaction:
--   Membership ID       -> membership_id (joined from members)
--   Items bought        -> line_count and total_units
--   Total items price   -> total_items_price
--   Total items weight  -> total_items_weight_kg
--
-- The totals are derived, not stored on transactions (assumptions.md S2.5), so a
-- header total can never drift from its own line items. membership_id is joined
-- rather than stored on transactions because it is NOT unique (A6) -- the foreign
-- key is member_id, and this view resolves it back to the business ID a reader of
-- the brief would expect to see. A transaction with no line items still appears,
-- with zero totals.
-- ---------------------------------------------------------------------------
CREATE VIEW v_transaction_totals AS
SELECT
    t.transaction_id,
    t.member_id,
    m.membership_id,
    t.status,
    t.transacted_at,
    COALESCE(SUM(ti.line_price), 0)::NUMERIC(14, 2)      AS total_items_price,
    COALESCE(SUM(ti.line_weight_kg), 0)::NUMERIC(13, 3)  AS total_items_weight_kg,
    COUNT(ti.transaction_item_id)                        AS line_count,
    COALESCE(SUM(ti.quantity), 0)                        AS total_units
FROM transactions t
JOIN members m ON m.member_id = t.member_id
LEFT JOIN transaction_items ti ON ti.transaction_id = t.transaction_id
GROUP BY t.transaction_id, t.member_id, m.membership_id, t.status, t.transacted_at;

-- ---------------------------------------------------------------------------
-- v_items_current
-- The brief lists four things known per item: Item Name, Manufacturer Name,
-- Cost, Weight. Since price moved to item_prices, this view is where all four
-- appear together again.
--
-- The price column is named selling_price, not cost: "Cost" is ambiguous between
-- the price charged to a customer and cost of goods sold, and assumptions.md
-- S2.14 resolves it as the former. The brief's own term is preserved in the
-- COMMENT below rather than in a column name that would re-open the ambiguity.
--
-- INNER JOIN to item_prices, deliberately: an item with no price row is not
-- sellable, so it should not appear in a catalogue listing. See S2.25.
-- ---------------------------------------------------------------------------
CREATE VIEW v_items_current AS
SELECT
    i.item_id,
    i.sku,
    i.item_name,
    m.manufacturer_name,
    p.unit_price AS selling_price,
    i.weight_kg,
    i.is_active,
    i.discontinued_at
FROM items i
JOIN manufacturers m ON m.manufacturer_id = i.manufacturer_id
JOIN item_prices  p ON p.item_id = i.item_id
                   AND upper(p.valid_period) IS NULL;

COMMENT ON VIEW v_items_current IS
    'Current catalogue. Maps the brief''s four per-item attributes: Item Name -> item_name, '
    'Manufacturer Name -> manufacturer_name, Cost -> selling_price, Weight (kg) -> weight_kg. '
    '"Cost" is read as the customer-facing selling price, not cost of goods sold (assumptions.md S2.14).';

-- ---------------------------------------------------------------------------
-- Indexes
-- Postgres does not create an index automatically for a plain foreign-key column
-- (only PRIMARY KEY / UNIQUE get one implicitly) -- each FK-following index below
-- is added explicitly, and each is annotated with the query or operation it serves.
-- ---------------------------------------------------------------------------

-- Non-unique by design: membership_id collides (see file header). Lets downstream
-- lookups ("find the member(s) behind this membership_id") avoid a sequential scan
-- without pretending the value is a key.
CREATE INDEX idx_members_membership_id ON members (membership_id);
COMMENT ON INDEX idx_members_membership_id IS
    'Non-unique lookup index on membership_id (business key collides by design -- see assumptions.md A6/S2.1).';

-- Serves both "a member's transaction history" lookups and ON DELETE RESTRICT on
-- transactions.member_id, which otherwise forces a sequential scan of transactions
-- on every attempted members delete to check for dependents.
CREATE INDEX idx_transactions_member_id ON transactions (member_id);
COMMENT ON INDEX idx_transactions_member_id IS
    'Speeds up per-member transaction lookups and the FK-RESTRICT dependent-row check on members deletes.';

-- Equality column first (status), range/sort column second (transacted_at DESC):
-- serves "completed transactions in the last N days", Logistics' worklist of pending
-- transactions ordered by recency, and similar status-filtered, time-ordered scans.
CREATE INDEX idx_transactions_status_transacted_at
    ON transactions (status, transacted_at DESC);
COMMENT ON INDEX idx_transactions_status_transacted_at IS
    'Status-filtered, recency-ordered transaction scans (e.g. pending/completed worklists).';

-- NOT currently used by query 02, and this comment has been corrected twice.
--
-- It first claimed an index-only scan, which was wrong: query 02 reports
-- order_count = COUNT(DISTINCT transaction_id), and transaction_id is not in this
-- index, so every probe visits the heap. It then claimed a measured latency win --
-- true at the time, when query 02 counted every line item and the planner chose a
-- Nested Loop probing this index once per item.
--
-- Query 02 now restricts to completed transactions (S2.12). Against that selective
-- join the planner prefers one hash join over a sequential scan to 200 index probes,
-- so this index is not selected at all. Re-measured (queries/RESULTS.md,
-- "idx_transaction_items_item_id"): EXPLAIN names it zero times, and dropping it
-- leaves an identical plan and identical timing within noise (177-182ms with,
-- 185ms without).
--
-- Kept for now rather than dropped as a side effect of a documentation pass. The
-- honest position is that its stated justification no longer holds: by the same
-- standard that removed idx_transaction_items_txn_covering below, an index the
-- planner never selects should go. Decide it deliberately, not incidentally.
CREATE INDEX idx_transaction_items_item_id
    ON transaction_items (item_id) INCLUDE (quantity);
COMMENT ON INDEX idx_transaction_items_item_id IS
    'Per-item lookups on transaction_items. No longer selected by query 02 since it filtered to completed transactions -- see queries/RESULTS.md.';

-- Serves item lookups/listings scoped to one manufacturer, and the FK-RESTRICT
-- dependent-row check on items.manufacturer_id.
CREATE INDEX idx_items_manufacturer_id ON items (manufacturer_id);
COMMENT ON INDEX idx_items_manufacturer_id IS
    'Speeds up per-manufacturer item listings and the FK-RESTRICT dependent-row check on manufacturers deletes.';

-- REMOVED after measurement (queries/RESULTS.md, "idx_transaction_items_txn_covering").
-- This index was provisional, on the theory that it would make "top 10 members by
-- spending" an index-only scan on transaction_items. At 180,504 transaction_items
-- rows / 60,000 transactions, EXPLAIN (ANALYZE, BUFFERS) on query 01 shows the
-- planner never chooses it: it prefers a Parallel Seq Scan feeding a Hash Join over
-- both a Nested Loop and an index-only path, because the query touches the large
-- majority of transaction_items rows regardless (41,970 of 60,000 transactions are
-- 'completed'), which is exactly the case a sequential scan is the correct plan for.
-- Dropping the index left the plan, the buffer count (shared hit=2,967 in both
-- cases), and the execution time unchanged. An index the planner never selects at
-- realistic volume only costs write throughput and storage on every insert/update to
-- transaction_items, so it was removed rather than kept as a hedge.

COMMIT;
