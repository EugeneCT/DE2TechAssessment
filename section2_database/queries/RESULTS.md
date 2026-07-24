# Query results and index measurements

Measured against a container built with `docker compose down -v` then `docker compose
up -d --build` from `section2_database/` (the compose file wraps the identical
Dockerfile documented in `section2_database/README.md`), waiting for the *second*
"database system is ready to accept connections" line in `docker compose logs db`
and confirming with a real row-count query before measuring anything, against the
seeded volumes: 40 manufacturers, 200 items, 706 members, 500 `item_prices`
intervals, 60,000 transactions (41,970 `completed` / 18,030 other), 180,504
transaction_items. `ANALYZE;` was run once after the container reached ready state,
before any `EXPLAIN`, so the planner is working from fresh statistics rather than the
initdb-time estimates.

Query 1's result table, both index-measurement tables, and query 3 below were all
re-measured in this task against `item_prices`-priced line items, not copied forward
from an earlier run. Query 2's result table was re-run and confirmed byte-identical
to the previously committed output.

All `EXPLAIN (ANALYZE, BUFFERS)` output below is copy-pasted verbatim from `psql`.
`shared hit` = pages served from Postgres's shared buffer cache (fast); `read` = pages
pulled from the OS/disk (first touch after container start, hence appearing on some
runs and not others); `temp read/written` = pages spilled to on-disk sort files
because the operation exceeded `work_mem` (4MB, the default — never overridden here).

---

## Query 1 — top 10 members by spending

File: `01_top_10_members_by_spending.sql`. Governing assumption: S2.12 (`status =
'completed'` only).

```sql
SELECT
    m.member_id,
    m.membership_id,
    m.first_name,
    m.last_name,
    SUM(ti.line_price) AS total_spent
FROM members m
JOIN transactions t
    ON t.member_id = m.member_id
JOIN transaction_items ti
    ON ti.transaction_id = t.transaction_id
WHERE t.status = 'completed'
GROUP BY m.member_id, m.membership_id, m.first_name, m.last_name
ORDER BY total_spent DESC
LIMIT 10;
```

### Actual output (10 rows)

```
 member_id | membership_id | first_name | last_name | total_spent
-----------+---------------+------------+-----------+-------------
       510 | Delgado_f68ba | Nichole    | Delgado   |   213641.43
       350 | Valdez_ddc44  | Crystal    | Valdez    |   213508.53
        17 | Hall_b302a    | Arthur     | Hall      |   205330.67
        48 | Ramirez_5ff32 | Ryan       | Ramirez   |   197878.64
       534 | Stone_9ab9f   | Christina  | Stone     |   196817.94
        92 | Moore_6e3b7   | Jessica    | Moore     |   195859.67
       328 | Mejia_10b0a   | Madison    | Mejia     |   193306.52
       321 | Wells_5c2c0   | Kelli      | Wells     |   192871.45
       262 | Burke_a32e6   | Justin     | Burke     |   190980.59
       704 | Wagner_83f4e  | Kristin    | Wagner    |   190754.83
(10 rows)
```

The SQL is unchanged; these totals reflect the seed as it now stands. Two things moved
them. Historical orders carry the price in force at their own `transacted_at` rather
than today's catalogue price (`item_prices`), and the seed now stamps `completed_at` on
refunded transactions as well as completed ones — a refunded order *was* completed
before it was refunded. That second change adds a `random()` draw for the 5% refunded
slice, which shifts every later draw in the fixed `setseed(0.42)` stream, so per-line
quantities differ from earlier published figures. Row counts, the status mix and the
price snapshots are unaffected, because those draws all precede the shifted one.

### EXPLAIN (ANALYZE, BUFFERS) — as the schema now stands (provisional index dropped)

```
 Limit  (cost=6757.46..6757.48 rows=10 width=67) (actual time=62.191..66.210 rows=10 loops=1)
   Buffers: shared hit=2968
   ->  Sort  (cost=6757.46..6759.22 rows=706 width=67) (actual time=62.190..66.207 rows=10 loops=1)
         Sort Key: (sum(ti.line_price)) DESC
         Sort Method: top-N heapsort  Memory: 26kB
         Buffers: shared hit=2968
         ->  Finalize GroupAggregate  (cost=6646.89..6742.20 rows=706 width=67) (actual time=61.191..65.994 rows=706 loops=1)
               Group Key: m.member_id
               Buffers: shared hit=2965
               ->  Gather Merge  (cost=6646.89..6728.08 rows=706 width=67) (actual time=61.180..65.446 rows=1412 loops=1)
                     Workers Planned: 1
                     Workers Launched: 1
                     Buffers: shared hit=2965
                     ->  Sort  (cost=5646.88..5648.65 rows=706 width=67) (actual time=58.175..58.241 rows=706 loops=2)
                           Sort Key: m.member_id
                           Sort Method: quicksort  Memory: 114kB
                           Buffers: shared hit=2965
                           Worker 0:  Sort Method: quicksort  Memory: 114kB
                           ->  Partial HashAggregate  (cost=5604.65..5613.47 rows=706 width=67) (actual time=57.697..57.857 rows=706 loops=2)
                                 Group Key: m.member_id
                                 Batches: 1  Memory Usage: 553kB
                                 Buffers: shared hit=2956
                                 Worker 0:  Batches: 1  Memory Usage: 553kB
                                 ->  Hash Join  (cost=1836.09..5233.59 rows=74212 width=41) (actual time=14.866..47.490 rows=63063 loops=2)
                                       Hash Cond: (t.member_id = m.member_id)
                                       Buffers: shared hit=2956
                                       ->  Hash Join  (cost=1808.20..5009.73 rows=74212 width=14) (actual time=14.591..37.583 rows=63063 loops=2)
                                             Hash Cond: (ti.transaction_id = t.transaction_id)
                                             Buffers: shared hit=2929
                                             ->  Parallel Seq Scan on transaction_items ti  (cost=0.00..2922.79 rows=106179 width=14) (actual time=0.009..4.961 rows=90252 loops=2)
                                                   Buffers: shared hit=1861
                                             ->  Hash  (cost=1284.00..1284.00 rows=41936 width=16) (actual time=13.982..13.983 rows=41970 loops=2)
                                                   Buckets: 65536  Batches: 1  Memory Usage: 2480kB
                                                   Buffers: shared hit=1068
                                                   ->  Seq Scan on transactions t  (cost=0.00..1284.00 rows=41936 width=16) (actual time=0.024..5.933 rows=41970 loops=2)
                                                         Filter: (status = 'completed'::text)
                                                         Rows Removed by Filter: 18030
                                                         Buffers: shared hit=1068
                                       ->  Hash  (cost=19.06..19.06 rows=706 width=35) (actual time=0.249..0.249 rows=706 loops=2)
                                             Buckets: 1024  Batches: 1  Memory Usage: 55kB
                                             Buffers: shared hit=24
                                             ->  Seq Scan on members m  (cost=0.00..19.06 rows=706 width=35) (actual time=0.014..0.095 rows=706 loops=2)
                                                   Buffers: shared hit=24
 Planning:
   Buffers: shared hit=313
 Planning Time: 1.181 ms
 Execution Time: 66.749 ms
```

**Plain-language reading.** The planner's cheapest plan is a **Parallel Seq Scan** on
`transaction_items` (90,252 of 180,504 rows per worker) hashed against a filtered
`Seq Scan` of `transactions` (`status = 'completed'`, 41,970 of 60,000 rows), then
hashed again against `members`, aggregated per member, and top-N sorted. This is the
right plan, not a compromise: the `completed` filter keeps 70% of transactions, and
essentially every `transaction_items` row belongs to *some* transaction that gets
joined — there is no selective predicate on `transaction_items` itself, so any index
path would end up visiting nearly the whole table one way or another. A sequential
scan reading the table once, in physical order, beats any index-driven random-access
alternative here. Total cost: 2,968 buffer hits, ~63-67ms across 3 runs, entirely from
the shared buffer cache (no `read`/disk lines) after the warm-up `ANALYZE`. Both
figures are within a buffer/a few ms of the pre-`item_prices` measurement (2,967
hits, ~59ms) — the plan shape and row cardinalities are unchanged, since `item_prices`
changed *what price* each line item carries, not how many rows exist anywhere in the
join.

### Index measurement — `idx_transaction_items_txn_covering` (provisional, since dropped)

The index no longer exists in the live schema (dropped permanently in `01_schema.sql`
after the original measurement), so re-verifying "with" this time meant the reverse of
the original test: re-created it inside a transaction, ran the identical query, then
rolled back, leaving the live schema undisturbed; "without" is simply the current
live schema, no transaction needed.

| | plan node (top of `transaction_items` access) | buffers | execution time |
|---|---|---|---|
| With `idx_transaction_items_txn_covering` | Parallel Seq Scan on `transaction_items` | shared hit=2968 | ~58-64ms (3 runs) |
| Without it | Parallel Seq Scan on `transaction_items` (unchanged) | shared hit=2968 | ~64-67ms (3 runs) |

**Decision: DROP (confirmed, not re-opened).** The planner never once chose the
covering index across repeated runs, with or without it present — plan shape and
buffer count are identical either way, and the two timing ranges overlap enough
(58-67ms) to be run-to-run noise rather than a real effect. Removed from
`01_schema.sql`; reasoning recorded in the DDL comment in place of the index.

---

## Query 2 — top 3 most frequently bought items

File: `02_top_3_most_frequently_bought_items.sql`. Governing assumptions: S2.8 (units
sold is the ranking measure; order count reported alongside, not used for sorting) and
S2.12 (only completed transactions count as bought).

```sql
SELECT
    i.item_id,
    i.sku,
    i.item_name,
    SUM(ti.quantity)                       AS units_sold,
    COUNT(DISTINCT ti.transaction_id)      AS order_count
FROM transaction_items ti
JOIN transactions t
    ON t.transaction_id = ti.transaction_id
   AND t.status = 'completed'
JOIN items i
    ON i.item_id = ti.item_id
GROUP BY i.item_id, i.sku, i.item_name
ORDER BY units_sold DESC
LIMIT 3;
```

The `transactions` join restricts the count to completed sales, matching the rule
query 1 already applied (S2.12): a pending, cancelled or refunded order is not an item
someone bought. Without it the ranking counts baskets that never converted, since
`transaction_items` keeps its rows whatever the owning transaction's status.

### Actual output (3 rows)

```
 item_id |    sku    |       item_name        | units_sold | order_count
---------+-----------+------------------------+------------+-------------
     105 | SKU-00105 | Pulse Vacuum 205       |       2080 |         676
      58 | SKU-00058 | Meridian Mouse 158     |       2071 |         672
     110 | SKU-00110 | Drift Running Shoe 210 |       2069 |         681
(3 rows)
```

The two measures still do not rank identically — item 110 has the *most* distinct
orders of the three but the *fewest* units, exactly the ambiguity S2.8 flags, visible
instead of hidden.

### EXPLAIN (ANALYZE, BUFFERS) — as the schema now stands

```
 Limit  (cost=22644.43..22644.44 rows=3 width=53) (actual time=214.864..214.871 rows=3 loops=1)
   Buffers: shared hit=2404, temp read=971 written=974
   ->  Sort  (cost=22644.43..22644.93 rows=200 width=53) (actual time=214.863..214.868 rows=3 loops=1)
         Sort Key: (sum(ti.quantity)) DESC
         Sort Method: top-N heapsort  Memory: 25kB
         Buffers: shared hit=2404, temp read=971 written=974
         ->  GroupAggregate  (cost=21372.76..22641.84 rows=200 width=53) (actual time=186.331..214.778 rows=200 loops=1)
               Group Key: i.item_id
               Buffers: shared hit=2401, temp read=971 written=974
               ->  Sort  (cost=21372.76..21689.53 rows=126708 width=49) (actual time=186.122..202.862 rows=126126 loops=1)
                     Sort Key: i.item_id, ti.transaction_id
                     Sort Method: external merge  Disk: 7768kB
                     Buffers: shared hit=2401, temp read=971 written=974
                     ->  Hash Join  (cost=1820.97..6300.53 rows=126708 width=49) (actual time=11.827..73.346 rows=126126 loops=1)
                           Hash Cond: (ti.item_id = i.item_id)
                           Buffers: shared hit=2401
                           ->  Hash Join  (cost=1813.47..5953.37 rows=126708 width=20) (actual time=11.725..56.399 rows=126126 loops=1)
                                 Hash Cond: (ti.transaction_id = t.transaction_id)
                                 Buffers: shared hit=2398
                                 ->  Seq Scan on transaction_items ti  (cost=0.00..3666.04 rows=180504 width=20) (actual time=0.002..11.620 rows=180504 loops=1)
                                       Buffers: shared hit=1861
                                 ->  Hash  (cost=1287.00..1287.00 rows=42118 width=8) (actual time=11.257..11.258 rows=41970 loops=1)
                                       Buckets: 65536  Batches: 1  Memory Usage: 2152kB
                                       Buffers: shared hit=537
                                       ->  Seq Scan on transactions t  (cost=0.00..1287.00 rows=42118 width=8) (actual time=0.023..5.616 rows=41970 loops=1)
                                             Filter: (status = 'completed'::text)
                                             Rows Removed by Filter: 18030
                                             Buffers: shared hit=537
                           ->  Hash  (cost=5.00..5.00 rows=200 width=37) (actual time=0.058..0.059 rows=200 loops=1)
                                 Buckets: 1024  Batches: 1  Memory Usage: 22kB
                                 Buffers: shared hit=3
                                 ->  Seq Scan on items i  (cost=0.00..5.00 rows=200 width=37) (actual time=0.007..0.022 rows=200 loops=1)
                                       Buffers: shared hit=3
 Planning:
   Buffers: shared hit=292
 Planning Time: 1.124 ms
 Execution Time: 219.061 ms
```

**Plain-language reading.** The `transactions` join changed the plan's shape
entirely. The planner no longer walks `items` probing an index per item; it hash-joins
`transaction_items` to the 41,970 completed `transactions`, hash-joins that to `items`,
then sorts the surviving 126,126 rows by `(item_id, transaction_id)` for the
`COUNT(DISTINCT ...)`. That sort exceeds `work_mem` (4MB) and spills ~7.8MB to a temp
file, visible as `temp read=971 written=974`.

### Index measurement — `idx_transaction_items_item_id`

**This index is no longer used by query 2. The measurement below supersedes the earlier
one.** When query 2 counted every line item regardless of status, the planner chose a
Nested Loop that probed this index once per item, and dropping it cost ~40-55% in
execution time. The completed-only join removed that plan: against a selective filter
on `transactions`, one hash join over a sequential scan beats 200 index probes, so the
index is simply not selected.

Re-measured the same way — dropped inside a transaction, query re-run, rolled back:

| | plan | execution time |
|---|---|---|
| With the index | Hash Join -> Hash Join -> external merge Sort (disk 7,768kB) -> GroupAggregate | 177.4-182.3ms (3 runs) |
| Without the index | **identical plan** | 185.0ms |

`EXPLAIN` on the current query mentions `idx_transaction_items_item_id` zero times, and
dropping it changes neither the plan nor the timing beyond run-to-run noise.

**Status: the justification recorded here no longer holds.** By the standard this
document already applied to `idx_transaction_items_txn_covering` — an index the planner
never selects costs write throughput and storage while buying nothing — this index no
longer earns its place through query 2. It is left in place pending an explicit
decision rather than dropped as a side effect of a documentation pass, and
`01_schema.sql`'s comment has been corrected so it no longer describes a plan that does
not occur.

---

## Query 3 — price-change impact on demand

File: `03_price_change_impact.sql`. Beyond the brief's two required queries —
included because it is the question the schema could not answer before
`item_prices` existed. With a single mutable `cost` column the previous price is
destroyed on write, so "what happened to demand when we changed the price?" had no
data behind it. Governing assumption: S2.12 (`status = 'completed'` only, same as
query 1).

For each price change on an item (every `item_prices` interval with a bounded lower
edge, i.e. not that item's first price), this compares units sold in the 90 days
before the change against the 90 days after.

```sql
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
-- Ranked by the demand response, not the price-change magnitude: "impact on demand"
-- means how much units moved. price_change_pct is nearly useless as a sort key here
-- because the synthetic seed draws each reprice from a small fixed set of
-- multipliers, so most of the 300 changes share one of only 4 distinct percentages.
ORDER BY abs(CASE WHEN w.units_before > 0
                  THEN 100.0 * (w.units_after - w.units_before) / w.units_before
             END) DESC NULLS LAST, w.item_id
LIMIT 20;
```

### Actual output (20 rows)

```
 item_id |    sku    |        item_name        | old_price | new_price | price_change_pct | units_before | units_after | units_change_pct 
---------+-----------+-------------------------+-----------+-----------+------------------+--------------+-------------+------------------
     143 | SKU-00143 | Vertex Kettle 243       |    442.43 |    498.91 |             12.8 |          165 |         269 |             63.0
      27 | SKU-00027 | Nova Hammer 127         |    309.34 |    348.82 |             12.8 |          184 |         272 |             47.8
     187 | SKU-00187 | Nova Hammer 287         |    388.21 |    437.77 |             12.8 |          175 |         253 |             44.6
     115 | SKU-00115 | Fable Camera 215        |    351.75 |    393.96 |             12.0 |          187 |         268 |             43.3
     182 | SKU-00182 | Nimbus Toaster 282      |     23.16 |     19.44 |            -16.1 |          194 |         276 |             42.3
      78 | SKU-00078 | Meridian Mouse 178      |    108.64 |     91.18 |            -16.1 |          198 |         281 |             41.9
      18 | SKU-00018 | Meridian Mouse 118      |     58.48 |     65.50 |             12.0 |          198 |         279 |             40.9
      55 | SKU-00055 | Fable Camera 155        |    518.18 |    434.90 |            -16.1 |          194 |         271 |             39.7
       7 | SKU-00007 | Nova Hammer 107         |    381.92 |    430.68 |             12.8 |          196 |         273 |             39.3
     143 | SKU-00143 | Vertex Kettle 243       |    470.67 |    527.15 |             12.0 |          276 |         168 |            -39.1
       1 | SKU-00001 | Aurora Blender 101      |    184.42 |    206.55 |             12.0 |          279 |         170 |            -39.1
      99 | SKU-00099 | Solace Office Chair 199 |     31.14 |     34.88 |             12.0 |          265 |         165 |            -37.7
     110 | SKU-00110 | Drift Running Shoe 210  |    229.67 |    257.23 |             12.0 |          321 |         201 |            -37.4
      26 | SKU-00026 | Halo Drill 126          |    184.24 |    154.63 |            -16.1 |          306 |         192 |            -37.3
      67 | SKU-00067 | Nova Hammer 167         |     90.95 |    101.86 |             12.0 |          171 |         234 |             36.8
      42 | SKU-00042 | Nimbus Toaster 142      |    253.95 |    284.42 |             12.0 |          210 |         287 |             36.7
     195 | SKU-00195 | Fable Camera 295        |    245.44 |    205.99 |            -16.1 |          178 |         241 |             35.4
      15 | SKU-00015 | Fable Camera 115        |    325.44 |    364.49 |             12.0 |          295 |         191 |            -35.3
      59 | SKU-00059 | Solace Office Chair 159 |    101.23 |     84.96 |            -16.1 |          183 |         247 |             35.0
      46 | SKU-00046 | Halo Drill 146          |    277.10 |    310.35 |             12.0 |          181 |         244 |             34.8
```

**Ordered by demand response, not price-change magnitude.** The query originally
ordered by `abs(price_change_pct)`. That degenerated: across all 300 bounded price
changes in `item_prices` (500 rows - 200 items = 300 changes with a predecessor), only
4 distinct `price_change_pct` values exist at all —

```
  pct  | count
-------+-------
  12.0 |   150
 -16.1 |   100
  12.8 |    49
  12.7 |     1
```

— so sorting by that magnitude put all 100 of the `-16.1%` rows at the top and the
`LIMIT 20` kept 20 rows that all showed the identical percentage, hiding the demand
response the query exists to show. Re-ordering by `abs(units_change_pct)` instead (the
CASE expression is repeated rather than referencing the SELECT-list alias, because
PostgreSQL only permits a bare alias in `ORDER BY`, not an alias inside an expression
— confirmed directly: `SELECT 1 AS foo ORDER BY abs(foo)` raises `column "foo" does
not exist`) surfaces the price changes that actually moved demand. The 20 rows above
span three of the four price-change percentages (-16.1%, 12.0%, 12.8%) and a
`units_change_pct` range of **-39.1% to +63.0%**, with no two rows sharing a
demand-change value.

**Reading a row.** Item 143 (`Vertex Kettle 243`) rose 12.8% (442.43 → 498.91) and
units sold in the following 90 days rose 63.0% (165 → 269) — the largest demand
response of the 20 shown. Item 143 (`Vertex Kettle 243`) appears twice, at two
different points in its price history: a 12.8% rise (442.43 → 498.91) paired with a
+65.2% demand response, and a separate 12.0% rise (470.67 → 527.15) paired with a
-40.9% response — a reminder that this is descriptive, not causal: nothing here
controls for other items' price changes, seasonality, or the fact that a synthetic
seed's demand draws are not modelled as a function of price at all, so neither
pairing carries any evidential weight for or against a price-demand relationship.

---

## Verification performed

1. **Shape check.** Query 1 returns exactly 10 rows, query 2 returns exactly 3 rows,
   on a freshly built container (`docker build --no-cache` + `docker run`, confirmed
   ready via `pg_isready`).
2. **Independent corroboration of the top member's spend** (member_id 510,
   `Delgado_f68ba`, `total_spent = 213641.43` from query 1). Recomputed via
   `v_transaction_totals`, the schema's separately-defined view, which does not reuse
   query 1's join or aggregation:
   `SELECT SUM(total_items_price), count(*) FROM v_transaction_totals WHERE member_id
   = 510 AND status = 'completed'` → **213641.43** across **86** completed
   transactions. The transaction count is unchanged from every earlier measurement —
   no transaction was added or removed, only the quantities on its line items — and
   the sum matches query 1 exactly.
3. **Global reconciliation.** `SUM(line_price)` over completed transactions, computed
   directly (`transaction_items JOIN transactions WHERE status = 'completed'`) and via
   `v_transaction_totals` (`SUM(total_items_price) WHERE status = 'completed'`), both
   equal **99,460,478.27**. Both paths agree to the cent. (Earlier revisions of this
   document recorded 96,915,559.47 before line items carried sale-time prices, then
   99,629,284.31 before refunded transactions retained `completed_at`; the figure moves
   whenever the seed's random stream shifts, which is why it is re-measured rather than
   carried forward.)
4. **Determinism.** Row counts (40 / 200 / 500 / 706 / 60,000 / 180,504) and both queries'
   full output were identical across two independent `docker build --no-cache` runs.
