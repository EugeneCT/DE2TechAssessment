# Temporal Item Pricing — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the single mutable `items.cost` column with a temporal `item_prices` table, so the catalogue records what an item sold for and when, without changing how historical spending is computed.

**Architecture:** `item_prices` holds one row per (item, validity interval) using a `TSTZRANGE` plus a `btree_gist` `EXCLUDE` constraint that makes overlapping history unrepresentable. `items.cost` is dropped; `v_items_current` restores the brief's flat item shape by selecting the open interval. The seed is rewritten so every `random()` draw stays in its current position in the `setseed(0.42)` stream, which keeps all row counts and query 2's answer byte-identical.

**Tech Stack:** PostgreSQL 16 (official Docker image), `btree_gist` extension, bash + `psql` for the access proof.

**Design doc:** `docs/design/2026-07-24-section2-item-price-history-design.md`

## Global Constraints

- Postgres **16**, official image, pinned in `section2_database/Dockerfile`. No base-image change.
- `btree_gist` is present in the image already — verified by listing `/usr/share/postgresql/16/extension/`. **No Dockerfile change is permitted by this plan.**
- The seed's `setseed(0.42)` stream position must be preserved exactly. Every `random()` call keeps its current ordinal.
- Money stays `NUMERIC(12,2)`. Never float. (`assumptions.md` S2.7)
- Numbers written into any `.md` must come from a live run, not from this plan's examples.
- Do not `git add` `CLAUDE.md`. Do not create `docs/superpowers/`.
- Commits: conventional-commit prefixes, matching the existing history (`feat:`, `fix:`, `docs:`, `chore:`). Write the message to a file and use `git commit -F` — these messages contain characters that break inline shell quoting.
- **Stage explicit paths only.** Never `git add -A` or `git commit -a`: the working tree carries the user's concurrent, unrelated edits to `assumptions.md` and `section3_system_design/design2_cloud_architecture/`. Do not touch, stage, revert, or comment on those files.
- `.github/workflows/tests.yml` runs both pytest suites on push. Any change to the Section 3 access suite must keep that workflow's invocation valid.
- The Section 3 access proof is a **containerized pytest suite** (`design1_database_access/tests/test_access.py`), not the `verify_access.sh` that earlier revisions of this plan referenced. That script was deleted on `main` in commit `1215a1d`.
- The container name used throughout is `section2_database-db-1`; DB `sales`; owner `sales_admin` / `sales_admin_dev_only`.

**Full rebuild command** (used in nearly every task — the seed only runs on an empty `$PGDATA`):

```bash
cd section2_database && docker compose down -v && docker compose up -d --build
```

Wait for the **second** `database system is ready to accept connections` log line before querying; `pg_isready` alone is not a sufficient signal (`assumptions.md` S2.22).

**Query shorthand** used below:

```bash
psql_admin() { docker exec -e PGPASSWORD=sales_admin_dev_only section2_database-db-1 \
    psql -U sales_admin -d sales -X -q -t -A -c "$1"; }
```

---

## File Structure

| File | Responsibility | Task |
|---|---|---|
| `section2_database/initdb/01_schema.sql` | DDL: drop `items.cost`, add `item_prices`, add `v_items_current` | 2, 3 |
| `section2_database/initdb/03_seed_sales.sql` | Stream-preserving generation of items, prices, and priced line items | 3 |
| `section2_database/initdb/04_roles.sql` | Grants on the new table and view; fix the now-stale comment at `:159` | 5 |
| `section3_system_design/design1_database_access/tests/test_access.py` | New access cases for `item_prices` and `v_items_current` | 6 |
| `section2_database/queries/03_price_change_impact.sql` | New: the query only `item_prices` can answer | 7 |
| `section2_database/queries/RESULTS.md` | Re-measured query 1 output | 7 |
| `section2_database/docs/er-diagram.md` | New entity and relationship | 8 |
| `assumptions.md` | S2.14 amended; S2.23–S2.25 added; line 529 corrected | 8 |
| `README.md`, `section2_database/README.md`, `section3_system_design/design1_database_access/README.md` | Table/view counts, query 1 figures, access-case count (realized: 32) | 7, 8 |

---

## Task 1: Prove random-stream preservation (GO/NO-GO gate)

**Nothing else in this plan is valid if this fails.** No repo file is modified in this task.

**Files:**
- Create: `/tmp/claude-1000/-home-xear-govtech-de-tha/d7b37e49-55fa-4dc2-bf1d-b55ce3e52721/scratchpad/stream_check.sql` (scratch only, never committed)

**Interfaces:**
- Consumes: nothing.
- Produces: a go/no-go decision. If NO-GO, stop and report — do not attempt tasks 2–8.

- [ ] **Step 1: Bring up the current (unmodified) database**

```bash
cd section2_database && docker compose down -v && docker compose up -d --build
```

Wait for the second readiness line, then confirm the baseline is the documented one:

```bash
docker exec -e PGPASSWORD=sales_admin_dev_only section2_database-db-1 \
  psql -U sales_admin -d sales -X -q -t -A \
  -c "SELECT count(*) FROM items; SELECT count(*) FROM transaction_items;"
```

Expected: `200` then `180504`. If either differs, stop — the starting point is not what this plan assumes.

- [ ] **Step 2: Write the stream-equivalence experiment**

The experiment runs both generation strategies in one session, each after its own `setseed(0.42)`, and compares (a) the values that must be unchanged and (b) the ten draws that follow — which is what proves the *stream position* is preserved, not just the values.

Write to `stream_check.sql`:

```sql
-- Strategy A: today's shape -- three draws per row in one INSERT ... SELECT target list.
SELECT setseed(0.42);
CREATE TEMP TABLE strategy_a AS
SELECT
    gs,
    1 + floor(random() * 40)::int              AS manufacturer_id,
    round((5 + random() * 495)::numeric, 2)    AS base_price,
    round((0.05 + random() * 24.95)::numeric, 3) AS weight_kg
FROM generate_series(1, 200) AS gs;
CREATE TEMP TABLE trailing_a AS
SELECT k, random() AS r FROM generate_series(1, 10) AS k;

-- Strategy B: the proposed shape -- identical target list, materialised as a temp table
-- that two later INSERTs read from.
SELECT setseed(0.42);
CREATE TEMP TABLE strategy_b AS
SELECT
    gs,
    1 + floor(random() * 40)::int              AS manufacturer_id,
    round((5 + random() * 495)::numeric, 2)    AS base_price,
    round((0.05 + random() * 24.95)::numeric, 3) AS weight_kg
FROM generate_series(1, 200) AS gs;
CREATE TEMP TABLE trailing_b AS
SELECT k, random() AS r FROM generate_series(1, 10) AS k;

-- Verdict.
SELECT
    (SELECT count(*) FROM strategy_a a JOIN strategy_b b USING (gs)
      WHERE a.manufacturer_id IS DISTINCT FROM b.manufacturer_id
         OR a.base_price      IS DISTINCT FROM b.base_price
         OR a.weight_kg       IS DISTINCT FROM b.weight_kg)  AS item_mismatches,
    (SELECT count(*) FROM trailing_a a JOIN trailing_b b USING (k)
      WHERE a.r IS DISTINCT FROM b.r)                        AS trailing_mismatches;
```

- [ ] **Step 3: Run it**

```bash
docker exec -i -e PGPASSWORD=sales_admin_dev_only section2_database-db-1 \
  psql -U sales_admin -d sales -X -q < "$SCRATCH/stream_check.sql"
```

Expected output: `item_mismatches = 0` and `trailing_mismatches = 0`.

- [ ] **Step 4: Record the verdict**

- **Both zero → GO.** Proceed to Task 2.
- **Either non-zero → NO-GO.** Stop. Report the actual numbers to the user. Do not proceed; the design's §4.1 assumption is false and the whole approach needs revisiting.

No commit — this task produces a decision, not an artifact.

---

## Task 2: Additive schema — `item_prices`, constraint, view

Purely additive. `items.cost` is untouched, the build stays green, and the new objects are proven to work in this Postgres before anything depends on them.

**Files:**
- Modify: `section2_database/initdb/01_schema.sql`

**Interfaces:**
- Produces: table `item_prices(item_price_id, item_id, unit_price, valid_period)`; view `v_items_current(item_id, sku, item_name, manufacturer_name, selling_price, weight_kg, is_active, discontinued_at)`. Tasks 3, 5, 6, 7 depend on exactly these names.

- [ ] **Step 1: Add the extension at the top of the transaction**

In `01_schema.sql`, immediately after `BEGIN;` (line 17):

```sql
-- Required for the EXCLUDE constraint on item_prices below: GiST does not index a
-- plain equality on bigint without it. Ships with the official postgres:16 image, so
-- no Dockerfile change is needed -- verified by listing
-- /usr/share/postgresql/16/extension/.
CREATE EXTENSION IF NOT EXISTS btree_gist;
```

- [ ] **Step 2: Add the table, after the `items` block (after line 76)**

```sql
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
```

- [ ] **Step 3: Add the view, after the `v_transaction_totals` block (after line 151)**

```sql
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
```

- [ ] **Step 4: Rebuild and confirm the build is green**

```bash
cd section2_database && docker compose down -v && docker compose up -d --build
```

Then:

```bash
docker exec -e PGPASSWORD=sales_admin_dev_only section2_database-db-1 \
  psql -U sales_admin -d sales -X -q -c "\d item_prices" -c "SELECT count(*) FROM v_items_current;"
```

Expected: the table description including `exclude_item_prices_item_id_valid_period_excl`, and `0` rows in the view (no price rows exist yet — correct for an INNER JOIN).

- [ ] **Step 5: Prove the EXCLUDE constraint actually bites**

```bash
docker exec -e PGPASSWORD=sales_admin_dev_only section2_database-db-1 \
  psql -U sales_admin -d sales -X -q -c "
    INSERT INTO item_prices (item_id, unit_price, valid_period)
    VALUES ((SELECT min(item_id) FROM items), 10.00, tstzrange(NULL, NULL, '[)'));
    INSERT INTO item_prices (item_id, unit_price, valid_period)
    VALUES ((SELECT min(item_id) FROM items), 20.00, tstzrange('2025-01-01', NULL, '[)'));"
```

Expected: the first INSERT succeeds; the second fails with
`ERROR:  conflicting key value violates exclusion constraint "item_prices_item_id_valid_period_excl"`.

Clean up the fixture row:

```bash
docker exec -e PGPASSWORD=sales_admin_dev_only section2_database-db-1 \
  psql -U sales_admin -d sales -X -q -c "DELETE FROM item_prices;"
```

- [ ] **Step 6: Commit**

```bash
git add section2_database/initdb/01_schema.sql
git commit -m "feat(section2): add item_prices temporal table and v_items_current view

item_prices records what an item sold for and when, using a tstzrange plus a
btree_gist EXCLUDE constraint so overlapping history is unrepresentable rather
than merely checkable. v_items_current selects the open interval and restores
the brief's flat per-item shape, naming the price selling_price to avoid the
COGS ambiguity that assumptions.md S2.14 resolves.

Additive only: items.cost is unchanged and still authoritative. The cutover
follows in the next commit.

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 3: Seed cutover — generate prices, reprice line items, drop `items.cost`

The risky task. Everything here is arranged so that the `setseed(0.42)` stream is untouched.

**Files:**
- Modify: `section2_database/initdb/01_schema.sql` (remove the `cost` column and its header note)
- Modify: `section2_database/initdb/03_seed_sales.sql:57-76`, `:163-174`, `:194-218`

**Interfaces:**
- Consumes: `item_prices`, `v_items_current` from Task 2.
- Produces: 200 items with no `cost` column; 500 `item_prices` rows (200 items × `(gs % 4) + 1` intervals = 50×1 + 50×2 + 50×3 + 50×4); 180,504 line items priced by the interval covering their `transacted_at`.

- [ ] **Step 1: Remove `cost` from the `items` DDL**

In `01_schema.sql`, delete line 63:

```sql
    cost             NUMERIC(12, 2) NOT NULL CHECK (cost >= 0),
```

And replace the second bullet of the file header (lines 13–15) — it currently says `items.cost is mutable`, which stops being true:

```sql
--   * unit_price / unit_weight_kg on transaction_items are snapshotted at time of sale,
--     not looked up live. Catalogue price lives in item_prices and changes over time;
--     without the snapshot, "top 10 members by spending" would reprice every past order
--     at whatever the item costs today.
```

- [ ] **Step 2: Replace the items generation with a stream-preserving temp table**

Replace `03_seed_sales.sql:57-76` entirely with:

```sql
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
CROSS JOIN LATERAL generate_series(0, g.gs % 4) AS gsk(k);
```

- [ ] **Step 3: Split the line-item INSERT so the temporal join cannot perturb the stream**

`quantity` is drawn by `random()` in this statement's target list. Adding a fourth join could change the scan order and therefore which row gets which draw. So the draws happen first, in a statement whose shape matches today's, and pricing happens second with no `random()` in it — the same idiom `tx_plan` already uses.

Replace `03_seed_sales.sql:163-174` with:

```sql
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
```

- [ ] **Step 4: Tighten the assertions**

The current check at `03_seed_sales.sql:207` accepts anything from 150,000 to 210,000 — wide enough that a gap in the interval tiling silently drops line items without failing the build. Replace the `ti_count` check and add two more, inside the existing `DO $$` block:

```sql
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
```

Add the three declarations to the `DECLARE` block:

```sql
    unpriced_items       BIGINT;
    price_rows           BIGINT;
```

- [ ] **Step 5: Rebuild**

```bash
cd section2_database && docker compose down -v && docker compose up -d --build
```

Expected: the build completes with no `RAISE EXCEPTION`. If any assertion fires, read its message — it names the exact failure — and fix before continuing.

- [ ] **Step 6: Confirm prices actually vary**

```bash
docker exec -e PGPASSWORD=sales_admin_dev_only section2_database-db-1 \
  psql -U sales_admin -d sales -X -q -c "
    SELECT count(DISTINCT unit_price) AS distinct_prices_charged
    FROM transaction_items WHERE item_id = (
      SELECT item_id FROM item_prices GROUP BY item_id HAVING count(*) = 4 LIMIT 1);"
```

Expected: greater than 1. If it is exactly 1, the temporal join is matching a single interval for every transaction and the boundaries are wrong.

- [ ] **Step 7: Commit**

```bash
git add section2_database/initdb/01_schema.sql section2_database/initdb/03_seed_sales.sql
git commit -m "feat(section2): move catalogue price into item_prices, drop items.cost

Items no longer carry a mutable cost column whose prior value is destroyed on
every UPDATE. Price lives in item_prices as a contiguous, non-overlapping
interval tiling, and line items are priced by the interval covering their own
transacted_at rather than by copying today's catalogue price.

The seed keeps every random() draw in its existing ordinal position: the price
draw moves out of the items INSERT into a temp table rather than being deleted,
and the line-item quantity draws are separated from the new temporal join. Row
counts and query 2's answer are unchanged as a result.

The transaction_items assertion becomes an equality check -- the previous range
of 150,000-210,000 would not have caught a gap in the interval tiling.

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 4: Verification gates 6.1–6.6

Proves the claims Task 3 makes. No production file changes; this task either passes or sends you back to Task 3.

**Files:**
- Create: `$SCRATCH/checksums_after.txt` (scratch only)

**Interfaces:**
- Consumes: the rebuilt database from Task 3.
- Produces: confirmation that row counts, determinism, coverage, and query 2 are unchanged.

- [ ] **Step 1: Row counts and coverage (gates 6.3, 6.4)**

```bash
docker exec -e PGPASSWORD=sales_admin_dev_only section2_database-db-1 \
  psql -U sales_admin -d sales -X -q -t -A -c "
    SELECT 'items',        count(*) FROM items
    UNION ALL SELECT 'item_prices',  count(*) FROM item_prices
    UNION ALL SELECT 'transactions', count(*) FROM transactions
    UNION ALL SELECT 'txn_items',    count(*) FROM transaction_items
    UNION ALL SELECT 'unpriced',     count(*) FROM items i
        WHERE NOT EXISTS (SELECT 1 FROM item_prices p WHERE p.item_id = i.item_id);"
```

Expected exactly: `items|200`, `item_prices|500`, `transactions|60000`, `txn_items|180504`, `unpriced|0`.

- [ ] **Step 2: Stream preservation against the pre-change build (gate 6.1)**

The baseline is the Task 2 commit — additive schema, original seed. That is **`4c6a7df`**. Use the
SHA, not `HEAD~1`: Task 3 may land as more than one commit, and the branch was rebased onto `main`
on 2026-07-24, so relative refs are unreliable here.

**The two databases must be run sequentially, not side by side.** Both compose projects publish
5432 on the host, so bringing the baseline up while the current one is running fails with a port
bind error. Tear each down before starting the other.

Save this checksum script to `$SCRATCH/checksums.sql`:

```sql
SELECT 'items'   AS t, md5(string_agg(manufacturer_id::text || ':' || weight_kg::text, ',' ORDER BY item_id)) FROM items
UNION ALL
SELECT 'txns',        md5(string_agg(member_id::text || ':' || status || ':' || transacted_at::text, ',' ORDER BY transaction_id)) FROM transactions
UNION ALL
SELECT 'txn_items',   md5(string_agg(transaction_id::text || ':' || item_id::text || ':' || quantity::text, ',' ORDER BY transaction_id, item_id)) FROM transaction_items;
```

Capture the **current** build first (it is already running from Task 3):

```bash
docker exec -i -e PGPASSWORD=sales_admin_dev_only section2_database-db-1 \
  psql -U sales_admin -d sales -X -q -t -A < "$SCRATCH/checksums.sql" > "$SCRATCH/after.txt"
cd /home/xear/govtech_de_tha/section2_database && docker compose down -v
```

Now the **baseline**, in a worktree, using the same compose project name so the container name is
identical and the command above works unchanged:

```bash
cd /home/xear/govtech_de_tha
git worktree add "$SCRATCH/baseline" 4c6a7df
cd "$SCRATCH/baseline/section2_database" && docker compose up -d --build
# wait for the second readiness line
docker exec -i -e PGPASSWORD=sales_admin_dev_only section2_database-db-1 \
  psql -U sales_admin -d sales -X -q -t -A < "$SCRATCH/checksums.sql" > "$SCRATCH/before.txt"
docker compose down -v
cd /home/xear/govtech_de_tha && git worktree remove "$SCRATCH/baseline"
```

Compare:

```bash
diff "$SCRATCH/before.txt" "$SCRATCH/after.txt" && echo "STREAM PRESERVED"
```

Expected: no differences, and `STREAM PRESERVED` printed.

**If `diff` reports anything, stop.** The stream was not preserved, Task 3 must be reworked — do
not proceed to Task 5, and do not update any published figure.

Finally, bring the current build back up for the remaining steps:

```bash
cd /home/xear/govtech_de_tha/section2_database && docker compose up -d --build
```

- [ ] **Step 3: Determinism, two fresh builds (gate 6.2)**

```bash
cd section2_database
docker compose down -v && docker compose build --no-cache && docker compose up -d
# capture md5 of item_prices and transaction_items including prices
docker compose down -v && docker compose build --no-cache && docker compose up -d
# capture again
```

Checksum query for both runs:

```sql
SELECT md5(string_agg(item_id::text || ':' || unit_price::text || ':' || valid_period::text, ',' ORDER BY item_id, valid_period)) FROM item_prices;
SELECT md5(string_agg(unit_price::text, ',' ORDER BY transaction_id, item_id)) FROM transaction_items;
```

Expected: identical across the two builds.

- [ ] **Step 4: Query 2 unchanged (gate 6.6)**

```bash
docker exec -i -e PGPASSWORD=sales_admin_dev_only section2_database-db-1 \
  psql -U sales_admin -d sales -X -q < section2_database/queries/02_top_3_most_frequently_bought_items.sql
```

Expected: output identical to the block already committed in `section2_database/queries/RESULTS.md` for query 2. Diff them explicitly rather than eyeballing.

- [ ] **Step 5: Record the results, no commit**

This task changes no tracked file. If every gate passed, note the confirmed figures for use in Task 7. If any failed, return to Task 3.

---

## Task 5: Grants on the new objects

**Files:**
- Modify: `section2_database/initdb/04_roles.sql` — add a block after the Sales section (after line 162), and fix the stale comment at line 159.

**Interfaces:**
- Consumes: `item_prices`, `v_items_current`.
- Produces: the grant state that Task 6 proves.

- [ ] **Step 1: Fix the comment that Task 3 made false**

`04_roles.sql:157-160` currently says the column list "deliberately exclud[es] cost, weight_kg and manufacturer_id". `cost` no longer exists. Replace that sentence:

```sql
-- item to find the row, is_active/discontinued_at to check its current state --
-- deliberately excluding weight_kg and manufacturer_id, which Sales' "remove old
-- items" duty never needs to read. Price is not on items at all (it lives in
-- item_prices), so no column-level exclusion is needed to withhold it.
```

- [ ] **Step 2: Add the grants**

```sql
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
-- this makes prices write-once for every team: the open interval overlaps any new
-- interval, so even holding INSERT, a repricing attempt is rejected with 23P01
-- before privileges are even considered. The brief names no pricing function among
-- its three teams, so repricing is an owner operation and is left out of the role
-- model entirely (assumptions.md S2.24).
GRANT INSERT ON item_prices TO sales_role;

-- Analytics reads price history -- this is the table's whole purpose.
GRANT SELECT ON item_prices TO analytics_role;
GRANT SELECT ON v_items_current TO analytics_role;

-- Logistics gets nothing here, and this is a deliberate exception to the default
-- privileges set further down this file. Their stated need is "the weight of the
-- total items bought"; weight is on items, which they already read. Price is not
-- weight, so the least-privilege position is to withhold it -- including through
-- v_items_current, which would otherwise expose it. item_prices is created in
-- 01_schema.sql, before this file runs, so it is not a "future" table and the
-- ALTER DEFAULT PRIVILEGES below does not reach it; the omission here is what
-- makes the denial real, and tests/test_access.py proves it.
```

- [ ] **Step 3: Rebuild and spot-check**

```bash
cd section2_database && docker compose down -v && docker compose up -d --build
docker exec -e PGPASSWORD=sales_admin_dev_only section2_database-db-1 \
  psql -U sales_admin -d sales -X -q -c "\dp item_prices" -c "\dp v_items_current"
```

Expected: `item_prices` shows `sales_role=a/` and `analytics_role=r/`; `v_items_current` shows `analytics_role=r/` only. No `logistics_role` on either.

- [ ] **Step 4: Commit**

```bash
git add section2_database/initdb/04_roles.sql
git commit -m "feat(section3): grant price access, withholding it from Logistics

Sales gets INSERT on item_prices -- with no cost column on items, they cannot
create a sellable item without it -- but no UPDATE, so prices are write-once.
Analytics reads both the table and v_items_current. Logistics gets neither: its
stated need is weight, and price is not weight.

That last denial is an explicit exception to the ALTER DEFAULT PRIVILEGES policy
lower in the file, which is noted inline: item_prices is created in 01_schema.sql
before this file runs, so it is not a future table and the default grant never
reaches it.

Also corrects a comment that Task 3 falsified -- it claimed the Sales column-level
SELECT on items deliberately excludes cost, a column that no longer exists.

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 6: Extend the access proof to cover price history

> **Rewritten 2026-07-24.** This task originally targeted `verify_access.sh`. That file was
> deleted on `main` (commit `1215a1d`) and replaced by a containerized pytest suite. The bash in
> the superseded Step 1 below is retained **only** as the specification of *which* cases to prove
> and *what SQL* proves them — every statement in it is still correct. Translate it into the
> suite's idiom; do not recreate the shell script.

**Files:**
- Modify: `section3_system_design/design1_database_access/tests/test_access.py`

**Interfaces:**
- Consumes: grants from Task 5.
- The suite is table-driven. `ALLOWED_CASES` and `DENIED_CASES` are lists of
  `pytest.param(AccessCase(user, password, sql), id="kebab-case-id")`, consumed by
  `test_allowed_access` and `test_denied_access`. Read the file before editing and match its
  existing helpers exactly — do not introduce new ones.
- Fixtures use `admin_sql(...)` for setup/teardown, `scope="module"`, yielding between setup and
  teardown (see the `future_table` fixture as the model).
- Produces: a passing suite. **Do not write a target count into the plan or any document — run it
  and record the number the run actually reports.** An earlier revision of this plan asserted
  "23 → 34" from arithmetic and was wrong twice.

**Two cases need a dedicated test, not a table entry.** The reprice denial and the UPDATE denial
must be shown to fail for *different reasons* — `23P01 exclusion_violation` versus permission
denial. `test_denied_access` only asserts that a statement failed, so routing both through it
would prove strictly less than the design claims. Add one test that asserts on the distinct error
text of each, following whatever error-capture mechanism `test_denied_access` already uses.

**A fixture is required for the write cases:** an item with no price row, so Sales' permitted
INSERT has a target. Model it on `future_table`, and tear down the price row *before* the item —
the FK is `ON DELETE RESTRICT`.

- [ ] **Step 1 (SUPERSEDED — specification only, do not run as bash)**

```bash
# =============================================================================
# item_prices / v_items_current
# =============================================================================
section "Price history -- reads"

expect_success \
    "Analytics reads item_prices" \
    analytics_svc analytics_svc_dev_only \
    "SELECT count(*) FROM item_prices;"

expect_success \
    "Analytics reads v_items_current" \
    analytics_svc analytics_svc_dev_only \
    "SELECT count(*) FROM v_items_current;"

expect_failure \
    "Logistics cannot read item_prices (needs weight, not price)" \
    logistics_svc logistics_svc_dev_only \
    "SELECT count(*) FROM item_prices;"

expect_failure \
    "Logistics cannot read v_items_current (price not leaked via the view)" \
    logistics_svc logistics_svc_dev_only \
    "SELECT count(*) FROM v_items_current;"

expect_failure \
    "Sales cannot read item_prices (INSERT granted without SELECT)" \
    sales_svc sales_svc_dev_only \
    "SELECT count(*) FROM item_prices;"

expect_failure \
    "Sales cannot read v_items_current" \
    sales_svc sales_svc_dev_only \
    "SELECT count(*) FROM v_items_current;"

section "Price history -- writes"

# Fixture: a fresh item with no price yet, so Sales' permitted INSERT has a target.
admin_sql "DELETE FROM item_prices WHERE item_id IN (SELECT item_id FROM items WHERE sku = 'SKU-VERIFY-PRICE');"
admin_sql "DELETE FROM items WHERE sku = 'SKU-VERIFY-PRICE';"
admin_sql "INSERT INTO items (sku, item_name, manufacturer_id, weight_kg)
           VALUES ('SKU-VERIFY-PRICE', 'Verify Fixture Item', (SELECT min(manufacturer_id) FROM manufacturers), 1.000);"

expect_success \
    "Sales prices a new item" \
    sales_svc sales_svc_dev_only \
    "INSERT INTO item_prices (item_id, unit_price, valid_period)
     SELECT item_id, 42.00, tstzrange(NULL, NULL, '[)') FROM items WHERE sku = 'SKU-VERIFY-PRICE';"

# The two-layer proof. This one is denied by the EXCLUDE constraint (23P01) even
# though sales_svc holds INSERT -- the open interval above overlaps every new one.
expect_failure \
    "Sales cannot reprice via a second interval (denied by EXCLUDE, not by privilege)" \
    sales_svc sales_svc_dev_only \
    "INSERT INTO item_prices (item_id, unit_price, valid_period)
     SELECT item_id, 99.00, tstzrange('2026-01-01', NULL, '[)') FROM items WHERE sku = 'SKU-VERIFY-PRICE';"

# This one is denied by the grant matrix instead -- the independent second layer.
expect_failure \
    "Sales cannot UPDATE item_prices (denied by privilege)" \
    sales_svc sales_svc_dev_only \
    "UPDATE item_prices SET unit_price = 1.00;"

expect_failure \
    "Analytics cannot INSERT into item_prices" \
    analytics_svc analytics_svc_dev_only \
    "INSERT INTO item_prices (item_id, unit_price, valid_period)
     SELECT item_id, 1.00, tstzrange('2000-01-01', '2000-02-01', '[)') FROM items WHERE sku = 'SKU-VERIFY-PRICE';"

expect_failure \
    "Analytics cannot UPDATE item_prices" \
    analytics_svc analytics_svc_dev_only \
    "UPDATE item_prices SET unit_price = 1.00;"

# Tear down the fixture: price row first, then the item (FK is ON DELETE RESTRICT).
admin_sql "DELETE FROM item_prices WHERE item_id IN (SELECT item_id FROM items WHERE sku = 'SKU-VERIFY-PRICE');"
admin_sql "DELETE FROM items WHERE sku = 'SKU-VERIFY-PRICE';"
```

- [ ] **Step 2: Run the full proof**

The self-contained run builds a fresh database and the pytest image, waits for the seed to be
queryable, and returns pytest's exit status:

```bash
cd /home/xear/govtech_de_tha/section3_system_design/design1_database_access
docker compose up --build --abort-on-container-exit --exit-code-from access-tests
```

Expected: exit status 0, every case passing. **Record the actual case count from this run** — it
is the number that goes into the docs in Task 8. Do not carry a predicted number forward.

Read the two denial assertions specifically. The reprice case must fail with
`conflicting key value violates exclusion constraint`, and the UPDATE case with
`permission denied for table item_prices`. **If both fail with the same error type, the two-layer
claim is not demonstrated** and the test needs adjusting — that pair is the whole point of the
task.

Then confirm the change did not break CI's invocation of the same suite:

```bash
grep -n "design1_database_access" /home/xear/govtech_de_tha/.github/workflows/tests.yml
```

- [ ] **Step 3: Commit**

```bash
git add section3_system_design/design1_database_access/tests/test_access.py
git commit -F <message-file>
```

Message body:

```
test(section3): prove price access for all three roles

Covers every role against both new objects rather than sampling. The pair worth
reading is Sales attempting a reprice versus Sales attempting an UPDATE: the
first is denied by the EXCLUDE constraint with 23P01 while holding INSERT, the
second by the grant matrix. Two independent mechanisms enforcing one policy, so
each is asserted on its own error text rather than on mere failure.

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>
```

---

## Task 7: New query 3, and re-measure query 1

**Files:**
- Create: `section2_database/queries/03_price_change_impact.sql`
- Modify: `section2_database/queries/RESULTS.md`
- Modify: `README.md`, `section2_database/README.md`

**Interfaces:**
- Consumes: the seeded database from Task 3.
- Produces: re-measured figures that Task 8's docs must agree with.

- [ ] **Step 1: Write query 3**

```sql
-- Price-change impact on demand.
--
-- Beyond the brief's two required queries. Included because it is the question the
-- schema could not answer before item_prices existed: with a single mutable cost
-- column, the previous price is destroyed on write, so "what happened when we changed
-- the price?" has no data behind it.
--
-- For each price change (every interval with a bounded lower edge, i.e. not an item's
-- first price), compare units sold in the 90 days before the change against the 90
-- days after. Only completed transactions count as demand, consistent with
-- assumptions.md S2.12.
WITH changes AS (
    SELECT
        p.item_id,
        lower(p.valid_period) AS changed_at,
        p.unit_price          AS new_price,
        lag(p.unit_price) OVER (PARTITION BY p.item_id ORDER BY lower(p.valid_period)
                                NULLS FIRST) AS old_price
    FROM item_prices p
),
bounded AS (
    SELECT * FROM changes WHERE changed_at IS NOT NULL AND old_price IS NOT NULL
),
windowed AS (
    SELECT
        b.item_id,
        b.changed_at,
        b.old_price,
        b.new_price,
        SUM(ti.quantity) FILTER (
            WHERE t.transacted_at >= b.changed_at - interval '90 days'
              AND t.transacted_at <  b.changed_at) AS units_before,
        SUM(ti.quantity) FILTER (
            WHERE t.transacted_at >= b.changed_at
              AND t.transacted_at <  b.changed_at + interval '90 days') AS units_after
    FROM bounded b
    JOIN transaction_items ti ON ti.item_id = b.item_id
    JOIN transactions t ON t.transaction_id = ti.transaction_id
                       AND t.status = 'completed'
    GROUP BY b.item_id, b.changed_at, b.old_price, b.new_price
)
SELECT
    w.item_id,
    i.sku,
    i.item_name,
    w.old_price,
    w.new_price,
    round(100.0 * (w.new_price - w.old_price) / w.old_price, 1) AS price_change_pct,
    w.units_before,
    w.units_after,
    CASE WHEN w.units_before > 0
         THEN round(100.0 * (w.units_after - w.units_before) / w.units_before, 1)
    END AS units_change_pct
FROM windowed w
JOIN items i ON i.item_id = w.item_id
WHERE w.units_before IS NOT NULL AND w.units_after IS NOT NULL
ORDER BY abs(w.new_price - w.old_price) / w.old_price DESC, w.item_id
LIMIT 20;
```

- [ ] **Step 2: Run all three queries and capture real output**

```bash
cd /home/xear/govtech_de_tha/section2_database
for q in queries/01_top_10_members_by_spending.sql \
         queries/02_top_3_most_frequently_bought_items.sql \
         queries/03_price_change_impact.sql; do
  echo "=== $q ==="
  docker exec -i -e PGPASSWORD=sales_admin_dev_only section2_database-db-1 \
    psql -U sales_admin -d sales -X -q < "$q"
done
```

- [ ] **Step 3: Update `RESULTS.md` with the captured output**

Replace the query 1 result block (around line 44) with the **actual** new output. Leave query 2's block untouched — Task 4 step 4 proved it unchanged. Add a query 3 section.

Also update the cross-reference near line 243, which currently cites
`Delgado_f68ba, total_spent = 218176.16` from query 1 — that figure changes.

`EXPLAIN (ANALYZE, BUFFERS)` measurements in `RESULTS.md` (lines 125–128, 216–219) describe plans over unchanged row counts, so re-run them and update only if the numbers actually moved. Do not copy the old numbers forward without re-running.

- [ ] **Step 4: Update the two READMEs**

- Root `README.md`: the Section 2 row says "5 tables + 2 views" style counts and lists row counts — update to reflect 6 tables, 3 views, and 500 `item_prices` rows.
- `section2_database/README.md`: 14 mentions of `cost` — each needs checking against the new schema. Any that describe `items.cost` as a column are now wrong.

- [ ] **Step 5: Commit**

```bash
git add section2_database/queries/ section2_database/README.md README.md
git commit -m "feat(section2): add price-change impact query, re-measure query 1

Query 3 is beyond the brief's two required statements and exists to demonstrate
what item_prices makes possible: units sold in the 90 days before versus after
each price change. With a single mutable cost column the previous price was
destroyed on write, so this question had no data behind it.

Query 1's SQL is unchanged -- it sums the generated line_price, which is exactly
the point of the sale-time snapshot -- but its output figures move now that
historical orders carry the price that was in force at the time. All published
figures re-measured against a live run.

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 8: ER diagram and the assumptions register

**Files:**
- Modify: `section2_database/docs/er-diagram.md`
- Modify: `assumptions.md`
- Modify: `section3_system_design/design1_database_access/README.md` (23 → the realized count, which was 32, not the 34 predicted here)

**Interfaces:**
- Consumes: everything above. This task publishes claims, so every number in it must come from a run already performed.

- [ ] **Step 1: Update the ER diagram**

In `er-diagram.md`, remove line 38 (`numeric cost "mutable, snapshotted at sale"`) from the `items` entity and add the new entity plus relationship:

```
    item_prices {
        bigint item_price_id PK
        bigint item_id FK
        numeric unit_price "price in force during valid_period"
        tstzrange valid_period "EXCLUDE prevents overlap; open upper bound = current"
    }
```

```
    items ||--|{ item_prices : "priced over time by"
```

Update the prose that follows to explain why price is temporal and weight is not.

- [ ] **Step 2: Amend S2.14 rather than duplicating it**

`assumptions.md:500`. The existing entry already resolves "Cost" as selling price. Extend it:

> …so this is the only reading that closes. **Resolved in naming as well as in prose:** the column is `item_prices.unit_price`, surfaced by `v_items_current` as `selling_price`, with the brief's own term recorded in a `COMMENT ON VIEW` so it stays traceable. Procurement cost / COGS is out of scope — the brief supplies no second price and no supplier relationship to attach one to.

- [ ] **Step 3: Correct the rejection list at `assumptions.md:529`**

It currently reads "Also rejected: item categories, a price-history table, and an audit table." Replace with:

> Also rejected: item categories and an audit table. A price-history table was rejected here in an earlier revision and has since been **built** — see S2.23. It passes the filter that excluded the others because it invents no columns: it reuses the price the brief already supplies and adds only time bounds, where a categories or audit table would have to invent every field it holds.

- [ ] **Step 4: Add S2.23, S2.24, S2.25**

Each in the register's five-heading form, with `Verify` commands that have actually been run:

- **S2.23** — temporal pricing. Evidence: 500 intervals across 200 items; a quarter never reprice; line items carry the price in force at their `transacted_at`. If wrong: the sale-time snapshot means query 1's SQL is unaffected regardless; only catalogue-side analysis would be lost.
- **S2.24** — prices are write-once for all three teams, enforced twice (grant matrix and `EXCLUDE`). Evidence: the dedicated two-layer test in `tests/test_access.py`, showing `23P01` for the reprice attempt and `permission denied` for the UPDATE.
- **S2.25** — an unpriced item is representable; a constraint trigger was rejected to keep procedural code out of the schema, and `v_items_current`'s INNER JOIN makes the failure fail-safe. Verify: the `LEFT JOIN … IS NULL` query returning 0 rows.

- [ ] **Step 5: Update the Design 1 README case count**

`section3_system_design/design1_database_access/README.md` and `VERIFICATION.md` state a case
count. Update both to the number Task 6's run actually reported — never to a predicted one. Then
sweep the repo for any other stale occurrence, including the root README and `CLAUDE.md`'s status
table (`CLAUDE.md` is untracked; fix it on disk but never stage it):

```bash
grep -rn "23/23\|23 cases\|23 access" --include="*.md" --include="*.py" --include="*.yml" .
```

Expected after the edit: no hits that refer to the current case count.

- [ ] **Step 6: Final full verification before committing docs**

```bash
cd section2_database && docker compose down -v && docker compose up -d --build
cd /home/xear/govtech_de_tha/section3_system_design/design1_database_access
docker compose up --build --abort-on-container-exit --exit-code-from access-tests
```

Expected: exit status 0, all cases passing. Every figure written in steps 1–5 must match this run.

- [ ] **Step 7: Commit**

```bash
git add assumptions.md section2_database/docs/er-diagram.md section3_system_design/design1_database_access/README.md
git commit -m "docs: record temporal pricing in the register and the ER diagram

S2.14 gains the naming resolution; S2.23-S2.25 cover the temporal design, the
write-once policy and its two enforcement layers, and the accepted unpriced-item
hole. The rejection list is corrected -- it still claimed a price-history table
had been rejected, which stopped being true.

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Self-review notes

**Spec coverage.** §3 schema → Task 2 + Task 3 step 1. §3.2 hole → Task 3 step 4 assertion, Task 8 S2.25. §4.1 stream → Task 1 (gate) + Task 3 step 2 + Task 4 step 2. §4.2 intervals → Task 3 step 2. §4.3 line pricing → Task 3 step 3. §5 RBAC → Task 5. §5.1 two layers → Task 6 cases 8–9. §5.2 default-privileges exception → Task 5 step 2. §6 gates → Tasks 1, 4, 6, 8 step 6. §7 queries → Task 7. §8 register → Task 8. §9 risks → mitigations are the Task 3 step 4 assertions and the Task 1/Task 4 gates.

**One deviation from the spec, deliberate.** The spec's §4.3 showed the temporal join added directly to the `transaction_items` INSERT. That would place a fourth join in a statement whose target list draws `random()` for `quantity`, risking a scan-order change and therefore a different draw per row — which would move query 2's answer. Task 3 step 3 splits it into `ti_plan` (draws, same shape as today) and a pricing INSERT (no `random()`). Same outcome, and the risk is removed rather than tested for.

**Known figure that this plan asserts but has not measured:** `item_prices` = 500 rows, from 200 items × `(gs % 4) + 1` intervals = 50×(1+2+3+4). This is arithmetic, not a measurement, and Task 3 step 4 turns it into a build-time assertion — so if the arithmetic is wrong the build fails loudly rather than shipping a wrong number.
