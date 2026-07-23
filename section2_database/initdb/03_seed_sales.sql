-- Section 2 seed -- synthetic sales catalogue and transaction history.
--
-- No sales data exists anywhere in the brief (assumptions.md S2.9): without a seed, both
-- required analyst queries (top 10 spenders, top 3 items) ship untested and return zero
-- rows. This file manufactures a deterministic catalogue of ~40 manufacturers / 200 items
-- and a transaction history of ~60,000 transactions / ~180,000 line items across the 706
-- members loaded by 02_seed_members.sql.
--
-- Determinism is a hard requirement: the same image must produce byte-identical seeded
-- data on every build, not just "similar-looking" data. Two things make that true here:
--   1. setseed(0.42) fixes the session's random() stream (must be the first statement --
--      it only affects random() calls made afterwards, in this same session).
--   2. Every random() call is driven by generate_series() processed by a single serial
--      scan, never by re-scanning a real table and hoping its physical/heap order matches
--      insertion order. Parallel workers get an independent random() stream each, which
--      would silently break determinism, so parallel query is disabled for this session.
-- All "point in time" values below (transacted_at, completed_at, discontinued_at) are
-- anchored to a fixed constant, never now() -- now() would make the seed depend on the
-- wall-clock instant the image happens to be built, defeating the whole point.

SELECT setseed(0.42);

SET max_parallel_workers_per_gather = 0;

BEGIN;

-- Fixed "as of" instant every relative timestamp below is computed from. Deliberately not
-- now(): a build run today and a build run next month must produce identical data.
CREATE TEMP TABLE seed_anchor (as_of TIMESTAMPTZ) ON COMMIT DROP;
INSERT INTO seed_anchor VALUES (TIMESTAMPTZ '2026-07-23 12:00:00+00');

-- ---------------------------------------------------------------------------
-- manufacturers (40)
-- Root name array is itself unique per row (indexed 1:1 by gs), so the concatenated
-- name is unique regardless of how the suffix array repeats -- satisfies
-- manufacturers.manufacturer_name UNIQUE without needing a dedup pass.
-- ---------------------------------------------------------------------------
INSERT INTO manufacturers (manufacturer_name)
SELECT
    (ARRAY[
        'Aegis','Northwind','Silverline','Ironclad','Bluepeak','Crestwood','Falcon','Granite',
        'Horizon','Ivory','Juniper','Kestrel','Lighthouse','Meridian','Nordic','Oakridge',
        'Pinnacle','Quarrystone','Redwood','Stonebridge','Timberline','Union','Vanguard','Westfield',
        'Anchor','Brightstar','Cobalt','Driftwood','Everline','Foundry','Glacier','Harborlight',
        'Ivyline','Jasper','Kingsley','Lonestar','Maplewood','Nimbus','Overlook','Prairie'
    ])[gs]
    || ' ' ||
    (ARRAY['Industries','Manufacturing','Corp','Group','Works','Holdings','Systems','& Co'])[1 + ((gs - 1) % 8)]
    AS manufacturer_name
FROM generate_series(1, 40) AS gs;

-- ---------------------------------------------------------------------------
-- items (200)
-- sku is the natural key (assumptions.md S2.13); item_name is cosmetic and need not be
-- unique. cost/weight_kg span a wide, plausible retail range.
-- ---------------------------------------------------------------------------
INSERT INTO items (sku, item_name, manufacturer_id, cost, weight_kg, is_active, discontinued_at)
SELECT
    'SKU-' || lpad(gs::text, 5, '0'),
    (ARRAY[
        'Aurora','Nimbus','Vertex','Zenith','Pulse','Halo','Nova','Ember','Quartz','Drift',
        'Cascade','Summit','Orbit','Lumen','Fable','Ridge','Harbor','Meridian','Solace','Terra'
    ])[1 + ((gs - 1) % 20)]
    || ' ' ||
    (ARRAY[
        'Blender','Toaster','Kettle','Stand Mixer','Vacuum','Drill','Hammer','Wrench Set','Backpack',
        'Running Shoe','Jacket','Watch','Headphones','Speaker','Camera','Monitor','Keyboard','Mouse',
        'Office Chair','Desk Lamp'
    ])[1 + ((gs - 1) % 20)]
    || ' ' || (100 + gs)::text,
    1 + floor(random() * (SELECT count(*) FROM manufacturers))::int,
    round((5 + random() * 495)::numeric, 2),
    round((0.05 + random() * 24.95)::numeric, 3),
    TRUE,
    NULL
FROM generate_series(1, 200) AS gs;

-- Lookup helpers: map a dense 0-based index to an item_id / member_id. Built from the
-- tables themselves (not hardcoded ranges) so the generation below is correct even if a
-- future schema change makes item_id/member_id non-contiguous.
CREATE TEMP TABLE item_meta AS SELECT count(*)::int AS n FROM items;
CREATE TEMP TABLE item_index (idx INT PRIMARY KEY, item_id BIGINT) ON COMMIT DROP;
INSERT INTO item_index
SELECT (row_number() OVER (ORDER BY item_id) - 1)::int, item_id
FROM items;

CREATE TEMP TABLE member_meta AS SELECT count(*)::int AS n FROM members;
CREATE TEMP TABLE member_index (idx INT PRIMARY KEY, member_id BIGINT) ON COMMIT DROP;
INSERT INTO member_index
SELECT (row_number() OVER (ORDER BY member_id) - 1)::int, member_id
FROM members;

-- ---------------------------------------------------------------------------
-- Transaction plan: every random draw for every transaction, computed once into a
-- temp table keyed by an explicit seq column. transactions is empty and freshly
-- created, so a single INSERT ... SELECT ... ORDER BY seq below assigns
-- transaction_id = seq for every row (fresh IDENTITY, default start 1 / increment 1,
-- no parallel insert, no concurrent writers). That equivalence is relied on directly
-- in the transaction_items step, instead of re-deriving these draws a second time or
-- round-tripping through RETURNING.
-- ---------------------------------------------------------------------------
CREATE TEMP TABLE tx_plan (
    seq            INT PRIMARY KEY,
    member_idx     INT,
    status_roll    DOUBLE PRECISION,
    transacted_at  TIMESTAMPTZ,
    item_count     INT,
    base_offset    INT
) ON COMMIT DROP;

INSERT INTO tx_plan (seq, member_idx, status_roll, transacted_at, item_count, base_offset)
SELECT
    gs,
    floor(random() * (SELECT n FROM member_meta))::int,
    random(),
    (SELECT as_of FROM seed_anchor) - (random() * interval '730 days'),
    1 + floor(random() * 5)::int,
    floor(random() * (SELECT n FROM item_meta))::int
FROM generate_series(1, 60000) AS gs
ORDER BY gs;

-- Status mix: 70% completed / 15% pending / 10% cancelled / 5% refunded. completed_at is
-- set if and only if completed (schema CHECK enforces this; the CASE below mirrors it so
-- the constraint can never actually fire), capped at the anchor so nothing "completes" in
-- the future.
INSERT INTO transactions (member_id, status, transacted_at, completed_at)
SELECT
    mi.member_id,
    CASE
        WHEN tp.status_roll < 0.70 THEN 'completed'
        WHEN tp.status_roll < 0.85 THEN 'pending'
        WHEN tp.status_roll < 0.95 THEN 'cancelled'
        ELSE 'refunded'
    END,
    tp.transacted_at,
    CASE
        WHEN tp.status_roll < 0.70
            THEN least(
                tp.transacted_at + interval '1 hour' + random() * interval '3 days',
                (SELECT as_of FROM seed_anchor)
            )
        ELSE NULL
    END
FROM tx_plan tp
JOIN member_index mi ON mi.idx = tp.member_idx
ORDER BY tp.seq;

-- ---------------------------------------------------------------------------
-- transaction_items (~180,000, driven by tx_plan.item_count, mean 3/transaction).
--
-- Per-transaction item selection uses (base_offset + j*7) mod item_count(=200) for
-- j = 0 .. item_count-1 (item_count <= 5). 7 is coprime with 200, so the 5 offsets
-- 0,7,14,21,28 are pairwise distinct mod 200 -- this is what guarantees no transaction
-- ever picks the same item twice, satisfying UNIQUE (transaction_id, item_id) by
-- construction rather than by ON CONFLICT DO NOTHING (which would silently under-fill
-- transactions that happened to roll a collision).
--
-- unit_price / unit_weight_kg are copied from items.cost / items.weight_kg *at insert
-- time* -- this is the snapshot the schema comment and assumptions.md S2.4 require.
-- transaction_id = tp.seq: see the comment on tx_plan above for why that equivalence
-- holds.
-- ---------------------------------------------------------------------------
INSERT INTO transaction_items (transaction_id, item_id, quantity, unit_price, unit_weight_kg)
SELECT
    tp.seq,
    ii.item_id,
    1 + floor(random() * 5)::int,
    it.cost,
    it.weight_kg
FROM tx_plan tp
CROSS JOIN LATERAL generate_series(0, tp.item_count - 1) AS gs(j)
JOIN item_index ii ON ii.idx = (tp.base_offset + gs.j * 7) % (SELECT n FROM item_meta)
JOIN items it ON it.item_id = ii.item_id
ORDER BY tp.seq, gs.j;

-- ---------------------------------------------------------------------------
-- Retire the 10 best-selling items. Ordering by line-item count (not item_id) makes
-- "at least one retired item still has historical line items" true by construction --
-- these are the items with the *most* transaction_items rows referencing them -- which
-- is exactly the scenario that proves ON DELETE RESTRICT (items -> transaction_items)
-- is protecting real history, not an edge case nobody hits.
-- ---------------------------------------------------------------------------
UPDATE items
SET is_active = FALSE,
    discontinued_at = (SELECT as_of FROM seed_anchor) - (random() * interval '400 days')
WHERE item_id IN (
    SELECT ti.item_id
    FROM transaction_items ti
    GROUP BY ti.item_id
    ORDER BY count(*) DESC, ti.item_id
    LIMIT 10
);

-- Assertions: fail the init loudly rather than silently shipping a thin or malformed seed.
DO $$
DECLARE
    tx_count             BIGINT;
    ti_count             BIGINT;
    retired_with_history BIGINT;
BEGIN
    SELECT count(*) INTO tx_count FROM transactions;
    IF tx_count <> 60000 THEN
        RAISE EXCEPTION 'sales seed: expected 60000 transactions, found %', tx_count;
    END IF;

    SELECT count(*) INTO ti_count FROM transaction_items;
    IF ti_count NOT BETWEEN 150000 AND 210000 THEN
        RAISE EXCEPTION 'sales seed: transaction_items count % is outside the expected ~180,000 range', ti_count;
    END IF;

    SELECT count(*) INTO retired_with_history
    FROM items i
    WHERE i.is_active = FALSE
      AND EXISTS (SELECT 1 FROM transaction_items ti WHERE ti.item_id = i.item_id);
    IF retired_with_history = 0 THEN
        RAISE EXCEPTION 'sales seed: expected at least one retired item with historical line items, found none';
    END IF;
END $$;

COMMIT;
