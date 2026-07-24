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
-- unique. base price/weight_kg span a wide, plausible retail range.
-- ---------------------------------------------------------------------------
-- The three random() draws below stay in exactly the order they were in when cost
-- lived on items (manufacturer_id, then price, then weight). Moving the price draw
-- out of the INSERT and into a temp table, rather than deleting it, is what keeps
-- setseed(0.42)'s stream position intact -- and therefore keeps every downstream
-- draw, every row count, and query 2's answer identical to the previous seed.
--
-- A temp table rather than a CTE: a plain WITH referenced by two statements can be
-- inlined and re-evaluated, silently giving each reader different random values.
CREATE TEMP TABLE item_gen ON COMMIT DROP AS
SELECT
    gs,
    'SKU-' || lpad(gs::text, 5, '0') AS sku,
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
    || ' ' || (100 + gs)::text AS item_name,
    1 + floor(random() * (SELECT count(*) FROM manufacturers))::int AS manufacturer_id,
    round((5 + random() * 495)::numeric, 2)                         AS base_price,
    round((0.05 + random() * 24.95)::numeric, 3)                    AS weight_kg
FROM generate_series(1, 200) AS gs;

INSERT INTO items (sku, item_name, manufacturer_id, weight_kg, is_active, discontinued_at)
SELECT sku, item_name, manufacturer_id, weight_kg, TRUE, NULL
FROM item_gen
ORDER BY gs;

-- Price intervals, derived deterministically from gs -- no random() is consumed here,
-- so the stream is untouched. gs % 4 gives 0..3 changes, so a quarter of the catalogue
-- never reprices at all (a single unbounded interval), which is the case that keeps the
-- open-interval lookup honest for items with no history.
--
-- Interval k spans [boundary(k), boundary(k+1)), with boundary(0) unbounded below and
-- boundary(n+1) unbounded above. Consecutive intervals share a boundary exactly, so the
-- tiling is contiguous by construction: no arithmetic can open a gap that would drop a
-- line item out of the temporal join below.
--
-- ORDER BY g.gs, gsk.k for the same reason every other INSERT here has one: without it the
-- insertion order is whatever the planner happens to produce, so item_price_id assignment is
-- not *guaranteed* stable across builds -- which is precisely what the byte-identical-rebuild
-- claim in this file's header rules out.
INSERT INTO item_prices (item_id, unit_price, valid_period)
SELECT
    i.item_id,
    round(g.base_price * (ARRAY[1.00, 1.12, 0.94, 1.06])[k + 1], 2),
    tstzrange(
        CASE WHEN k = 0 THEN NULL
             ELSE (SELECT as_of FROM seed_anchor) - interval '730 days'
                  + ((730.0 * k / ((g.gs % 4) + 1))::double precision * interval '1 day')
        END,
        CASE WHEN k = (g.gs % 4) THEN NULL
             ELSE (SELECT as_of FROM seed_anchor) - interval '730 days'
                  + ((730.0 * (k + 1) / ((g.gs % 4) + 1))::double precision * interval '1 day')
        END,
        '[)'
    )
FROM item_gen g
JOIN items i ON i.sku = g.sku
CROSS JOIN LATERAL generate_series(0, g.gs % 4) AS gsk(k)
ORDER BY g.gs, gsk.k;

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
-- unit_price is snapshotted from the item_prices interval covering the transaction's own
-- transacted_at, and unit_weight_kg from items.weight_kg, both *at insert time* -- this is
-- the snapshot the schema comment and assumptions.md S2.4 require.
-- transaction_id = tp.seq: see the comment on tx_plan above for why that equivalence
-- holds.
--
-- quantity is drawn by random() in this step's target list. Adding a fourth join could
-- change the scan order and therefore which row gets which draw, so the draws happen
-- first, in a statement whose shape matches the pre-item_prices one, and pricing happens
-- second with no random() in it -- the same idiom tx_plan already uses.
-- ---------------------------------------------------------------------------
CREATE TEMP TABLE ti_plan ON COMMIT DROP AS
SELECT
    tp.seq,
    ii.item_id,
    1 + floor(random() * 5)::int AS quantity,
    it.weight_kg,
    tp.transacted_at
FROM tx_plan tp
CROSS JOIN LATERAL generate_series(0, tp.item_count - 1) AS gs(j)
JOIN item_index ii ON ii.idx = (tp.base_offset + gs.j * 7) % (SELECT n FROM item_meta)
JOIN items it ON it.item_id = ii.item_id
ORDER BY tp.seq, gs.j;

-- No random() below this line for line items: the price comes from whichever interval
-- contains the transaction's own timestamp. This is the snapshot assumptions.md S2.4
-- requires, and it is now a real lookup rather than a copy of a single mutable column.
INSERT INTO transaction_items (transaction_id, item_id, quantity, unit_price, unit_weight_kg)
SELECT
    tip.seq,
    tip.item_id,
    tip.quantity,
    p.unit_price,
    tip.weight_kg
FROM ti_plan tip
JOIN item_prices p ON p.item_id = tip.item_id
                  AND p.valid_period @> tip.transacted_at
ORDER BY tip.seq, tip.item_id;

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
    unpriced_items       BIGINT;
    price_rows           BIGINT;
    retired_with_history BIGINT;
BEGIN
    SELECT count(*) INTO tx_count FROM transactions;
    IF tx_count <> 60000 THEN
        RAISE EXCEPTION 'sales seed: expected 60000 transactions, found %', tx_count;
    END IF;

    SELECT count(*) INTO ti_count FROM transaction_items;
    IF ti_count <> 180504 THEN
        RAISE EXCEPTION 'sales seed: expected exactly 180504 transaction_items, found % -- a gap in the item_prices interval tiling drops rows through the temporal join silently, so this is an equality check, not a range', ti_count;
    END IF;

    SELECT count(*) INTO unpriced_items FROM items i
    WHERE NOT EXISTS (SELECT 1 FROM item_prices p WHERE p.item_id = i.item_id);
    IF unpriced_items <> 0 THEN
        RAISE EXCEPTION 'sales seed: % item(s) have no price row and are unsellable', unpriced_items;
    END IF;

    SELECT count(*) INTO price_rows FROM item_prices;
    IF price_rows <> 500 THEN
        RAISE EXCEPTION 'sales seed: expected 500 item_prices rows (200 items, gs%%4+1 intervals each), found %', price_rows;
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
