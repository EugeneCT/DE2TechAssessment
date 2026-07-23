# Query results and index measurements

Measured against a container built with `docker build -t section2-sales-db .` (no
cache) from `section2_database/`, run with `docker run -p 5432:5432 section2-sales-db`,
against the seeded volumes: 40 manufacturers, 200 items, 706 members, 60,000
transactions (41,970 `completed` / 18,030 other), 180,504 transaction_items. `ANALYZE;`
was run once after the container reached ready state, before any `EXPLAIN`, so the
planner is working from fresh statistics rather than the initdb-time estimates.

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
       510 | Delgado_f68ba | Nichole    | Delgado   |   218176.16
       577 | Peck_723a2    | Jacqueline | Peck      |   206424.75
       350 | Valdez_ddc44  | Crystal    | Valdez    |   205331.58
       502 | Davis_dbcb2   | Erin       | Davis     |   191913.31
        92 | Moore_6e3b7   | Jessica    | Moore     |   191271.34
        17 | Hall_b302a    | Arthur     | Hall      |   190850.86
       518 | Fuller_9068b  | Lori       | Fuller    |   187958.91
        63 | Lynch_49515   | Joshua     | Lynch     |   187499.70
       327 | Ruiz_e89df    | Teresa     | Ruiz      |   186625.26
       704 | Wagner_83f4e  | Kristin    | Wagner    |   184132.68
(10 rows)
```

### EXPLAIN (ANALYZE, BUFFERS) — as the schema now stands (provisional index dropped)

```
 Limit  (cost=6756.31..6756.34 rows=10 width=67) (actual time=54.865..58.539 rows=10 loops=1)
   Buffers: shared hit=2967
   ->  Sort  (cost=6756.31..6758.08 rows=706 width=67) (actual time=54.864..58.537 rows=10 loops=1)
         Sort Key: (sum(ti.line_price)) DESC
         Sort Method: top-N heapsort  Memory: 26kB
         Buffers: shared hit=2967
         ->  Finalize GroupAggregate  (cost=6645.75..6741.06 rows=706 width=67) (actual time=53.920..58.367 rows=706 loops=1)
               Group Key: m.member_id
               Buffers: shared hit=2964
               ->  Gather Merge  (cost=6645.75..6726.94 rows=706 width=67) (actual time=53.906..57.823 rows=1412 loops=1)
                     Workers Planned: 1
                     Workers Launched: 1
                     Buffers: shared hit=2964
                     ->  Sort  (cost=5645.74..5647.50 rows=706 width=67) (actual time=51.048..51.104 rows=706 loops=2)
                           Sort Key: m.member_id
                           Sort Method: quicksort  Memory: 114kB
                           Buffers: shared hit=2964
                           ->  Partial HashAggregate  (cost=5603.51..5612.33 rows=706 width=67) (actual time=50.652..50.800 rows=706 loops=2)
                                 Group Key: m.member_id
                                 Batches: 1  Memory Usage: 553kB
                                 Buffers: shared hit=2956
                                 ->  Hash Join  (cost=1835.54..5232.84 rows=74134 width=41) (actual time=14.798..41.697 rows=63063 loops=2)
                                       Hash Cond: (t.member_id = m.member_id)
                                       Buffers: shared hit=2956
                                       ->  Hash Join  (cost=1807.65..5009.18 rows=74134 width=14) (actual time=14.503..33.296 rows=63063 loops=2)
                                             Hash Cond: (ti.transaction_id = t.transaction_id)
                                             Buffers: shared hit=2929
                                             ->  Parallel Seq Scan on transaction_items ti  (cost=0.00..2922.79 rows=106179 width=14) (actual time=0.006..6.065 rows=90252 loops=2)
                                                   Buffers: shared hit=1861
                                             ->  Hash  (cost=1284.00..1284.00 rows=41892 width=16) (actual time=14.052..14.053 rows=41970 loops=2)
                                                   Buckets: 65536  Batches: 1  Memory Usage: 2480kB
                                                   Buffers: shared hit=1068
                                                   ->  Seq Scan on transactions t  (cost=0.00..1284.00 rows=41892 width=16) (actual time=0.013..6.970 rows=41970 loops=2)
                                                         Filter: (status = 'completed'::text)
                                                         Rows Removed by Filter: 18030
                                                         Buffers: shared hit=1068
                                       ->  Hash  (cost=19.06..19.06 rows=706 width=35) (actual time=0.259..0.259 rows=706 loops=2)
                                             Buckets: 1024  Batches: 1  Memory Usage: 55kB
                                             Buffers: shared hit=24
                                             ->  Seq Scan on members m  (cost=0.00..19.06 rows=706 width=35) (actual time=0.023..0.109 rows=706 loops=2)
                                                   Buffers: shared hit=24
 Planning Time: 1.150 ms
 Execution Time: 59.095 ms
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
alternative here. Total cost: 2,967 buffer hits, ~59ms, entirely from the shared
buffer cache (no `read`/disk lines) after the warm-up `ANALYZE`.

### Index measurement — `idx_transaction_items_txn_covering` (provisional, since dropped)

Tested by dropping the index inside a transaction and re-running the identical query,
then rolling back (so the live schema was undisturbed during measurement; the drop
was later applied permanently to `01_schema.sql`).

| | plan node (top of `transaction_items` access) | buffers | execution time |
|---|---|---|---|
| With `idx_transaction_items_txn_covering` | Parallel Seq Scan on `transaction_items` | shared hit=2967 | ~58-65ms (3 runs) |
| Without it | Parallel Seq Scan on `transaction_items` (unchanged) | shared hit=2967 | ~58-63ms (3 runs) |

**Decision: DROP.** The planner never once chose the covering index across repeated
runs — plan shape, buffer count, and timing are indistinguishable with and without
it. Removed from `01_schema.sql`; reasoning recorded in the DDL comment in place of
the index.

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

| | plan | buffers | execution time |
|---|---|---|---|
| With the index | Nested Loop → Index Scan (`idx_transaction_items_item_id`) → Incremental Sort → GroupAggregate | shared hit=144,597 read=793 | 129.5-138.7ms (multiple runs) |
| Without the index | Seq Scan → Hash Join → **external merge Sort (disk: 11,112kB)** → GroupAggregate | shared hit=1,867, **temp read=1,389 written=1,393** | 199.1-211.9ms (multiple runs) |

Without the index, the required `(item_id, transaction_id)` sort of all 180,504 rows
exceeds `work_mem` (4MB) and spills ~11MB to a temp file on disk — visibly present as
`temp read`/`written` buffers, absent from the with-index plan. That external sort is
the reason execution time is ~40-55% *slower* without the index, even though its raw
shared-buffer-hit count is far lower: shared-buffer hits are cache reads (fast); temp
disk I/O is not.

**Decision: KEEP, but the DDL comment was wrong and has been corrected.** The index
does not produce an index-only scan for this query (it can't — `transaction_id` isn't
in it) but it demonstrably changes the plan and measurably reduces execution time by
avoiding a disk-spilling sort. `01_schema.sql`'s comment on
`idx_transaction_items_item_id` now describes this actual mechanism instead of the
originally-assumed index-only-scan behaviour.

---

## Verification performed

1. **Shape check.** Query 1 returns exactly 10 rows, query 2 returns exactly 3 rows,
   on a freshly built container (`docker build --no-cache` + `docker run`, confirmed
   ready via `pg_isready`).
2. **Independent corroboration of the top member's spend** (member_id 510,
   `Delgado_f68ba`, `total_spent = 218176.16` from query 1). Recomputed two
   different ways, neither reusing query 1's join/aggregation:
   - Via `v_transaction_totals` (the schema's separately-defined view):
     `SELECT SUM(total_items_price) FROM v_transaction_totals WHERE member_id = 510
     AND status = 'completed'` → **218176.16**.
   - Via a `LATERAL` per-transaction subquery, cross-checked against the transaction
     count: 86 completed transactions for member 510, summing to **218176.16**.
   Both match query 1's reported figure exactly.
3. **Global reconciliation.** `SUM(line_price)` over completed transactions, computed
   directly (`transaction_items JOIN transactions WHERE status = 'completed'`) and via
   `v_transaction_totals` (`SUM(total_items_price) WHERE status = 'completed'`), both
   equal **96,915,559.47**.
4. **Determinism.** Row counts (40 / 200 / 706 / 60,000 / 180,504) and both queries'
   full output were identical across two independent `docker build --no-cache` runs.
