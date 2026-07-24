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
       510 | Delgado_f68ba | Nichole    | Delgado   |   223287.99
       577 | Peck_723a2    | Jacqueline | Peck      |   212597.15
       350 | Valdez_ddc44  | Crystal    | Valdez    |   210525.78
       502 | Davis_dbcb2   | Erin       | Davis     |   198011.21
        92 | Moore_6e3b7   | Jessica    | Moore     |   197047.30
        17 | Hall_b302a    | Arthur     | Hall      |   193844.53
        63 | Lynch_49515   | Joshua     | Lynch     |   193077.94
       518 | Fuller_9068b  | Lori       | Fuller    |   192059.51
       130 | Hunter_c76d0  | Danielle   | Hunter    |   190487.49
       327 | Ruiz_e89df    | Teresa     | Ruiz      |   190252.13
(10 rows)
```

Every member's total moved compared to the pre-`item_prices` figures (historical orders
now carry the price in force at their own `transacted_at`, not today's catalogue
price); ranks 7-9 also reshuffled: `Lynch_49515` moved ahead of `Fuller_9068b`, and
`Hunter_c76d0` entered the top 10 in place of `Wagner_83f4e`, which dropped out.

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

File: `02_top_3_most_frequently_bought_items.sql`. Governing assumption: S2.8 (units
sold is the ranking measure; order count reported alongside, not used for sorting).

```sql
SELECT
    i.item_id,
    i.sku,
    i.item_name,
    SUM(ti.quantity)                       AS units_sold,
    COUNT(DISTINCT ti.transaction_id)      AS order_count
FROM transaction_items ti
JOIN items i
    ON i.item_id = ti.item_id
GROUP BY i.item_id, i.sku, i.item_name
ORDER BY units_sold DESC
LIMIT 3;
```

### Actual output (3 rows)

```
 item_id |    sku    |       item_name        | units_sold | order_count
---------+-----------+------------------------+------------+-------------
     110 | SKU-00110 | Drift Running Shoe 210 |       2951 |         955
     148 | SKU-00148 | Ember Wrench Set 248   |       2930 |         957
     186 | SKU-00186 | Halo Drill 286         |       2926 |         965
(3 rows)
```

Note the two measures do not rank identically (item 186 has the *most* distinct
orders of the three but the *fewest* units) — exactly the ambiguity S2.8 flags,
visible instead of hidden.

### EXPLAIN (ANALYZE, BUFFERS) — as the schema now stands

```
 Limit  (cost=27127.58..27127.58 rows=3 width=53) (actual time=129.533..129.535 rows=3 loops=1)
   Buffers: shared hit=144597 read=793 dirtied=1
   ->  Sort  (cost=27127.58..27128.08 rows=200 width=53) (actual time=129.531..129.533 rows=3 loops=1)
         Sort Key: (sum(ti.quantity)) DESC
         Sort Method: top-N heapsort  Memory: 25kB
         Buffers: shared hit=144597 read=793 dirtied=1
         ->  GroupAggregate  (cost=118.11..27124.99 rows=200 width=53) (actual time=3.489..129.443 rows=200 loops=1)
               Group Key: i.item_id
               Buffers: shared hit=144594 read=793 dirtied=1
               ->  Incremental Sort  (cost=118.11..25769.21 rows=180504 width=49) (actual time=2.666..115.154 rows=180504 loops=1)
                     Sort Key: i.item_id, ti.transaction_id
                     Presorted Key: i.item_id
                     Full-sort Groups: 200  Sort Method: quicksort  Average Memory: 30kB  Peak Memory: 30kB
                     Pre-sorted Groups: 200  Sort Method: quicksort  Average Memory: 93kB  Peak Memory: 93kB
                     Buffers: shared hit=144594 read=793 dirtied=1
                     ->  Nested Loop  (cost=0.56..14648.14 rows=180504 width=49) (actual time=0.029..86.280 rows=180504 loops=1)
                           Buffers: shared hit=144594 read=793 dirtied=1
                           ->  Index Scan using items_pkey on items i  (cost=0.14..17.97 rows=200 width=37) (actual time=0.013..0.138 rows=200 loops=1)
                                 Buffers: shared hit=23 dirtied=1
                           ->  Index Scan using idx_transaction_items_item_id on transaction_items ti  (cost=0.42..64.12 rows=903 width=20) (actual time=0.016..0.354 rows=903 loops=200)
                                 Index Cond: (item_id = i.item_id)
                                 Buffers: shared hit=144571 read=793
 Planning Time: 0.916 ms
 Execution Time: 129.648 ms
```

**Plain-language reading.** This is **not** the index-only scan the original DDL
comment promised. The query needs `transaction_id` (for `COUNT(DISTINCT
transaction_id)`), and `idx_transaction_items_item_id` only carries `item_id` +
`quantity` — so every probe visits the heap. Instead, the planner runs a **Nested
Loop**: for each of the 200 items (via `items_pkey`), probe
`idx_transaction_items_item_id` for that item's ~903 rows, feeding an **Incremental
Sort** (the index already hands rows in `item_id` order, so only the `transaction_id`
ordering within each group needs sorting) into the `GroupAggregate`. The buffer count
looks alarming (144,597) but these are almost all `shared hit` cache pages revisited
across the 200 nested-loop iterations, not disk reads.

### Index measurement — `idx_transaction_items_item_id`

Tested the same way: dropped inside a transaction, query re-run, rolled back.
Re-verified in this task (index still present in the live schema — it was kept, not
dropped):

| | plan | buffers | execution time |
|---|---|---|---|
| With the index | Nested Loop → Index Scan (`idx_transaction_items_item_id`) → Incremental Sort → GroupAggregate | shared hit=145,397 | 127.9-138.7ms (3 runs) |
| Without the index | Seq Scan → Hash Join → **external merge Sort (disk: 11,112kB)** → GroupAggregate | shared hit=1,867, **temp read=1,389 written=1,393** | 205.5-225.6ms (3 runs) |

The with-index buffer count this run (145,397, all shared-buffer-cache hits, no disk
`read`) differs cosmetically from the previously published 144,597 shared hit + 793
read + 1 dirtied (≈145,391 pages touched, some cold): the total pages touched is
within 6 of the earlier run, and the earlier run's `read`/`dirtied` lines were
explicitly flagged above as appearing "on some runs and not others" depending on what
was already cache-resident — exactly what happened here. The without-index numbers
(shared hit=1,867, temp read=1,389, written=1,393, 11,112kB spilled to disk) are
byte-identical to the previously published measurement.

Without the index, the required `(item_id, transaction_id)` sort of all 180,504 rows
exceeds `work_mem` (4MB) and spills ~11MB to a temp file on disk — visibly present as
`temp read`/`written` buffers, absent from the with-index plan. That external sort is
the reason execution time is ~48-76% *slower* without the index this run (previously
measured ~40-55%; the exact percentage moves with host load between sessions, but the
disk-spill size and buffer counts driving the conclusion did not move), even though
its raw shared-buffer-hit count is far lower: shared-buffer hits are cache reads
(fast); temp disk I/O is not.

**Decision: KEEP, but the DDL comment was wrong and has been corrected.** The index
does not produce an index-only scan for this query (it can't — `transaction_id` isn't
in it) but it demonstrably changes the plan and measurably reduces execution time by
avoiding a disk-spilling sort. `01_schema.sql`'s comment on
`idx_transaction_items_item_id` now describes this actual mechanism instead of the
originally-assumed index-only-scan behaviour.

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
ORDER BY abs(w.new_price - w.old_price) / w.old_price DESC, w.item_id
LIMIT 20;
```

### Actual output (20 rows)

```
 item_id |    sku    |        item_name        | old_price | new_price | price_change_pct | units_before | units_after | units_change_pct
---------+-----------+-------------------------+-----------+-----------+------------------+--------------+-------------+------------------
      91 | SKU-00091 | Cascade Jacket 191      |     16.02 |     13.44 |            -16.1 |          202 |         282 |             39.6
      22 | SKU-00022 | Nimbus Toaster 122      |     18.26 |     15.32 |            -16.1 |          216 |         220 |              1.9
     170 | SKU-00170 | Drift Running Shoe 270  |     31.33 |     26.29 |            -16.1 |          241 |         272 |             12.9
      99 | SKU-00099 | Solace Office Chair 199 |     34.88 |     29.27 |            -16.1 |          225 |         227 |              0.9
     154 | SKU-00154 | Lumen Speaker 254       |     40.24 |     33.77 |            -16.1 |          247 |         257 |              4.0
     131 | SKU-00131 | Cascade Jacket 231      |     49.82 |     41.81 |            -16.1 |          239 |         239 |              0.0
     102 | SKU-00102 | Nimbus Toaster 202      |     96.66 |     81.12 |            -16.1 |          205 |         217 |              5.9
      18 | SKU-00018 | Meridian Mouse 118      |     65.50 |     54.97 |            -16.1 |          254 |         261 |              2.8
      19 | SKU-00019 | Solace Office Chair 119 |     98.35 |     82.54 |            -16.1 |          235 |         238 |              1.3
      35 | SKU-00035 | Fable Camera 135        |    152.10 |    127.65 |            -16.1 |          266 |         238 |            -10.5
      54 | SKU-00054 | Lumen Speaker 154       |    131.51 |    110.37 |            -16.1 |          266 |         269 |              1.1
     186 | SKU-00186 | Halo Drill 286          |    106.13 |     89.07 |            -16.1 |          193 |         219 |             13.5
     126 | SKU-00126 | Halo Drill 226          |     90.33 |     75.81 |            -16.1 |          229 |         216 |             -5.7
      58 | SKU-00058 | Meridian Mouse 158      |    135.06 |    113.35 |            -16.1 |          321 |         292 |             -9.0
      34 | SKU-00034 | Lumen Speaker 134       |    118.08 |     99.10 |            -16.1 |          263 |         232 |            -11.8
     147 | SKU-00147 | Nova Hammer 247         |    276.79 |    232.30 |            -16.1 |          269 |         214 |            -20.4
      90 | SKU-00090 | Drift Running Shoe 190  |    130.65 |    109.65 |            -16.1 |          283 |         226 |            -20.1
       2 | SKU-00002 | Nimbus Toaster 102      |     57.86 |     48.56 |            -16.1 |          216 |         215 |             -0.5
      11 | SKU-00011 | Cascade Jacket 111      |    358.92 |    301.23 |            -16.1 |          267 |         230 |            -13.9
     195 | SKU-00195 | Fable Camera 295        |    245.44 |    205.99 |            -16.1 |          200 |         240 |             20.0
(20 rows)
```

**Why every row shows the same -16.1% price change.** This is a property of the seed
generator, checked directly rather than assumed: across all 300 bounded price changes
in `item_prices` (500 rows - 200 items = 300 changes with a predecessor), only 4
distinct `price_change_pct` values exist at all —

```
  pct  | count
-------+-------
 -16.1 |   100
  12.0 |   150
  12.7 |     1
  12.8 |    49
```

`ORDER BY abs(...)/old_price DESC` correctly sorts `-16.1%` (the largest-magnitude
change) first, and since 100 of the 300 candidate rows carry it, all 20 rows the
`LIMIT` keeps share it. This was checked for degeneracy before being accepted: none of
the 300 candidate rows were eliminated by the query's final
`units_before IS NOT NULL AND units_after IS NOT NULL` filter (all 300 have both
windows populated), so the repeated value is a real feature of a seed generator that
draws each reprice from a small fixed set of multipliers, not a bug that silently
emptied the result set. `units_change_pct` still varies row to row (range: -20.4% to
+39.6% here) because demand, unlike the seeded price multiplier, is not fixed by the
generator.

**Reading a row.** Item 91 (`Cascade Jacket 191`) was cut 16.1% (16.02 → 13.44) and
units sold in the following 90 days rose 39.6% (202 → 282) — the largest demand
response of the 20 shown. Item 147 (`Nova Hammer 247`) also saw the same -16.1% cut
but units *fell* 20.4% (269 → 214) — a reminder that this is descriptive, not causal:
nothing here controls for other items' price changes, seasonality, or the fact that
a synthetic seed's demand draws are not modelled as a function of price at all, so a
negative correlation here carries no more evidential weight than a positive one.

---

## Verification performed

1. **Shape check.** Query 1 returns exactly 10 rows, query 2 returns exactly 3 rows,
   on a freshly built container (`docker build --no-cache` + `docker run`, confirmed
   ready via `pg_isready`).
2. **Independent corroboration of the top member's spend** (member_id 510,
   `Delgado_f68ba`, `total_spent = 223287.99` from query 1). Recomputed two
   different ways, neither reusing query 1's join/aggregation:
   - Via `v_transaction_totals` (the schema's separately-defined view):
     `SELECT SUM(total_items_price) FROM v_transaction_totals WHERE member_id = 510
     AND status = 'completed'` → **223287.99**.
   - Via a `LATERAL` per-transaction subquery, cross-checked against the transaction
     count: 86 completed transactions for member 510 (unchanged from the
     pre-`item_prices` count — no transaction was added or removed, only its price),
     summing to **223287.99**.
   Both match query 1's reported figure exactly.
3. **Global reconciliation.** `SUM(line_price)` over completed transactions, computed
   directly (`transaction_items JOIN transactions WHERE status = 'completed'`) and via
   `v_transaction_totals` (`SUM(total_items_price) WHERE status = 'completed'`), both
   equal **99,629,284.31** (up from the pre-`item_prices` **96,915,559.47** — every
   completed line item now carries the price in force at its own sale time instead of
   whatever `items.cost` held at last measurement).
4. **Determinism.** Row counts (40 / 200 / 706 / 60,000 / 180,504) and both queries'
   full output were identical across two independent `docker build --no-cache` runs.
