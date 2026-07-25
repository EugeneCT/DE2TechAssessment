# Section 2: Sales Database

A PostgreSQL database for the e-commerce company's sales transactions, stood up from a
Dockerfile with the DDL baked in, seeded deterministically, and queried for the two analyst
questions the brief asks for.

## 1. Overview

Section 1's pipeline sorts membership applications into successful and unsuccessful. The
brief's own words for Section 2: "Successful applications should be sent to a location for
storage and reference." This database is that location — the `members` table is loaded
directly from Section 1's real output (706 successful applicants, `section1_data_pipeline/data/successful/successful_20260723T1000.csv`,
copied into `seed/members.csv`), not a fabrication.

The rest of the schema — manufacturers, items, item prices, transactions, transaction line
items — models the sales side the brief describes: items have a name, manufacturer, cost, and
weight; transactions belong to a member and contain items with a total price and total weight.

The brief's per-item "Cost" is the one attribute that is not a plain column. Price changes over a
catalogue's life, and a single mutable column destroys the previous value on every write, so
price lives in `item_prices` as one row per validity interval and
[`v_items_current`](docs/er-diagram.md) puts all four brief attributes back in one place
(`item_name`, `manufacturer_name`, `selling_price`, `weight_kg`). Weight stays a column on
`items`: the brief ties it to Logistics' total-weight need, and line items already snapshot it.

None of that sales data exists anywhere in the brief's inputs, so it is generated
deterministically (Section 7). The database is designed to answer the two required analyst
queries (Section 6) and, per the brief's instruction to "design your database to account for a
wide range of business use cases," a broader set of queries than just those two — Section 4, and
the worked example in Section 6.3.

## 2. Quick start

Every command below was run against this exact repository state before being written down.

### Build and run (the Dockerfile — what the brief asks for)

```bash
cd section2_database
docker build -t section2-sales-db .
docker run -d --name sales-db -p 5432:5432 section2-sales-db
```

`docker build` copies the DDL (`initdb/01_schema.sql`), the members seed
(`seed/members.csv`, `initdb/02_seed_members.sql`), and the sales seed
(`initdb/03_seed_sales.sql`) into the image. The official Postgres entrypoint runs those
`/docker-entrypoint-initdb.d/*.sql` files, in that lexical order, the first time the container
starts against an empty data directory — so `docker run` is what actually creates the schema
and loads the data, not `docker build`.

**`pg_isready` alone reports ready too early to trust.** The official Postgres image starts a
*transient, init-only* server to run `docker-entrypoint-initdb.d`, and that server answers
`pg_isready` while the seed is still loading, several seconds before it hands off to the final
server. A client that connects at that signal can get `FATAL: the database system is shutting
down`, or connect successfully but see partially-seeded tables — this was reproduced directly
against the *old* healthcheck (`pg_isready` alone): a query run right after `docker compose`
reported the container `healthy` returned `0` rows from `transaction_items`.

**The `docker run` path (the Dockerfile — the primary artifact) has no healthcheck at all**, so
for it the reliable signal is still the **second** `database system is ready to accept
connections` line in the container logs — the entrypoint prints it once for the temporary init
server and once for the final one:

```bash
until [ "$(docker logs sales-db 2>&1 | grep -c 'database system is ready to accept connections')" -ge 2 ]; do
  sleep 0.5
done
```

Measured wall-clock time from `docker run` to that second log line: **~6-7 seconds** on this
machine, confirmed by direct timing (`docker logs`-based measurement, not `pg_isready`) both
on a cached build and a `docker build --no-cache` build.

**The `docker-compose.yml` healthcheck was fixed, not just documented around (`554ea71`).**
`pg_isready` alone would pass against the transient server too, so the fixed healthcheck adds a
query against the seeded data:

```yaml
test:
  - CMD-SHELL
  - pg_isready -U sales_admin -d sales -q && psql -U sales_admin -d sales -tAc 'SELECT 1 FROM transaction_items LIMIT 1' | grep -q 1
```

`healthy` now cannot be reported until both the schema and the seed have completed — a client
that trusted `pg_isready` alone would read an empty `transaction_items`. Verified: querying
with zero delay after `docker compose` reports the container `healthy` now returns the full row
counts (706 members, 200 items, 180,504 line items), not `0` rows (`assumptions.md` S2.22).

### Connect and run the queries

No `psql` client is required on the host — the container has one:

```bash
docker exec -it -e PGPASSWORD=sales_admin_dev_only sales-db psql -U sales_admin -d sales
```

Run the queries from the host, piping the file into the same client. The first two are the ones
the brief asks for; the third is the worked example of the "wider range of business use cases"
clause:

```bash
docker exec -i -e PGPASSWORD=sales_admin_dev_only sales-db psql -U sales_admin -d sales \
  < queries/01_top_10_members_by_spending.sql
docker exec -i -e PGPASSWORD=sales_admin_dev_only sales-db psql -U sales_admin -d sales \
  < queries/02_top_3_most_frequently_bought_items.sql
docker exec -i -e PGPASSWORD=sales_admin_dev_only sales-db psql -U sales_admin -d sales \
  < queries/03_price_change_impact.sql
```

All three were run this way against a freshly built container; output matches Section 6 and
`queries/RESULTS.md` exactly.

### Compose (convenience alternative, not the primary artifact)

```bash
docker compose up -d
```

`docker-compose.yml` wraps the same Dockerfile with a named volume and a healthcheck for
local iteration — it is not a substitute for the Dockerfile the brief asks for, which stands
up the same database on its own with `docker build` + `docker run` and no compose dependency.
Per the finding above, `docker compose ps` reporting `healthy` **can** be trusted as proof the
seed has finished — that is what the fixed healthcheck now checks.

### Teardown

```bash
docker rm -f sales-db          # if started with docker run
docker compose down -v         # if started with docker compose (drops the named volume too)
```

## 3. Schema

The ERD below is exported from the live database, so it shows every object as it actually
stands: the six base tables with their columns and relationships, the temporal price model
(`items` + `item_prices` with its `valid_period`), and all three read views drawn as entities —
`v_transaction_totals`, `v_items_current`, and `v_member_profile` (whose columns are
`member_id`, `age`, `above_18`, `status`, `joined_at` — no name, contact detail or `membership_id`;
see Section 3, Design 1). [`docs/er-diagram.md`](docs/er-diagram.md) records the reasoning behind
the schema's structural choices. Full DDL: [`initdb/01_schema.sql`](initdb/01_schema.sql).

![Section 2 sales database entity-relationship diagram](ERD.png)

| Table | Holds | Load-bearing detail |
|---|---|---|
| `manufacturers` | One row per manufacturer | `manufacturer_name` is `UNIQUE`; nothing else references a manufacturer by name |
| `members` | The 706 successful Section 1 applicants | Surrogate `member_id` primary key; `membership_id` is a non-unique, indexed business attribute (Section 4) |
| `items` | The sales catalogue | `sku` is the unique natural key; `weight_kg` is the current, mutable catalogue value; price is not a column here — it lives in `item_prices`; `is_active` soft-deletes a retired item |
| `item_prices` | Price history — one row per validity interval (500 rows) | `valid_period` is a `TSTZRANGE`; a GiST `EXCLUDE` constraint makes overlapping intervals for the same item unrepresentable, not just checkable |
| `transactions` | One row per order (header only, no lines) | `status` is `TEXT` + `CHECK`, gated with `completed_at` by a same-row constraint (`(status = 'completed') = (completed_at IS NOT NULL)`) |
| `transaction_items` | Line items — one row per (transaction, item) | `unit_price`/`unit_weight_kg` are snapshotted at sale time; `line_price`/`line_weight_kg` are `GENERATED ALWAYS ... STORED` from `quantity * unit_*` |
| `v_transaction_totals` (view) | Per-transaction `total_items_price` / `total_items_weight_kg`, computed live | `LEFT JOIN` + `COALESCE(..., 0)`, so a transaction with zero line items still appears, with zero totals, instead of vanishing from the view |
| `v_items_current` (view) | Current catalogue price per item — the open `item_prices` interval | `INNER JOIN` to `item_prices` where `upper(valid_period) IS NULL`; an item with no open price row is not sellable and correctly does not appear |
| `v_member_profile` (view) | Analytics' reduced-disclosure membership view (Section 3 design) | Exposes no direct identifier: no name, `email`, `mobile_no`, `date_of_birth` or `membership_id` (which encodes the surname). Only `member_id`, derived `age` (as of 2026-07-23), `above_18`, `status`, `joined_at`. Pseudonymisation, not formal anonymity |

## 4. Design decisions

**Surrogate `member_id`, because `membership_id` collides.** The brief's ID format is
`<last_name>_<sha256(YYYYMMDD)[:5]>`, and two applicants sharing a surname and a birthday mint
the identical ID. This isn't hypothetical here: Section 1's real output has Kenneth Williamson
and Bethany Williamson both minting `Williamson_2b72a` — confirmed again directly against the
running database (`SELECT count(*), count(DISTINCT membership_id) FROM members` →
**706 / 705**). A column that isn't unique can't be a primary key, so `members` uses a
`BIGINT GENERATED ALWAYS AS IDENTITY` surrogate (`member_id`) as the primary key and keeps
`membership_id` as an indexed (`idx_members_membership_id`), non-unique business attribute.

Downstream transaction ingestion must therefore never resolve a member by `membership_id`
alone. It must carry the database `member_id` returned at member creation (or resolve through a
separately unique attribute such as normalized email). If a legacy source supplies only the
colliding business ID, the load is rejected as ambiguous rather than attaching a sale to an
arbitrary person.

**`sku` as the catalogue natural key.** The brief lists item name, manufacturer, cost, and
weight — no SKU. The alternative to introducing one was making `(item_name, manufacturer_id)`
unique, which would reject a legitimate second row for the same product in a different pack
size or colour from the same manufacturer. Worse, it directly threatens the required top-3
query: if a real catalogue's variants were forced to share one row (or split under a
name-mangling workaround), `SUM(quantity)` would either merge distinct products or
under-count a product's variants. `sku` gives each variant its own row and its own identity,
so nothing is invented to make the query pass — the query passes because the model is right.

**Price and weight snapshotted on line items.** Catalogue values change. `items.weight_kg` is
mutable in place, and the catalogue price is a succession of `item_prices` intervals of which
only one is open at a time. If "top 10 members by spending" priced historical orders at
whichever price is current *today* instead of the price paid at the time, every past order
would silently reprice whenever the catalogue changed, and yesterday's leaderboard would not
match today's rerun over the same completed transactions.
`transaction_items.unit_price`/`unit_weight_kg` are therefore written once, at insert time —
`unit_price` from the `item_prices` interval covering the order's own `transacted_at` — and
never updated afterward.

The seeded data demonstrates this on its own; nothing has to be mutated to show it. `SKU-00003`
(`item_id` 3) repriced three times:

```
 item_price_id | unit_price |                    valid_period
---------------+------------+-----------------------------------------------------
             6 |     197.68 | (,"2025-01-22 00:00:00+00")
             7 |     221.40 | ["2025-01-22 00:00:00+00","2025-07-23 12:00:00+00")
             8 |     185.82 | ["2025-07-23 12:00:00+00","2026-01-22 00:00:00+00")
             9 |     209.54 | ["2026-01-22 00:00:00+00",)
```

`v_items_current` reports one price for it — the open interval's, `209.54`. Its line items
report four, each one the price that was open on the day the order was placed:

```sql
SELECT ti.unit_price, count(*) AS line_items,
       min(t.transacted_at)::date AS first_sold, max(t.transacted_at)::date AS last_sold
FROM transaction_items ti JOIN transactions t USING (transaction_id)
WHERE ti.item_id = 3
GROUP BY ti.unit_price ORDER BY first_sold;

 unit_price | line_items | first_sold | last_sold
------------+------------+------------+------------
     197.68 |        215 | 2024-07-23 | 2025-01-21
     221.40 |        207 | 2025-01-22 | 2025-07-22
     185.82 |        212 | 2025-07-25 | 2026-01-21
     209.54 |        236 | 2026-01-22 | 2026-07-22
```

Every sale-date range falls inside its own interval's bounds, and 634 of those 870 line items
are priced at something `v_items_current` no longer sells for. The same check across the whole
table:

```sql
SELECT count(*) AS line_items_total,
       count(*) FILTER (WHERE ti.unit_price <> c.selling_price) AS priced_off_todays_catalogue,
       count(*) FILTER (WHERE ti.unit_price <> p.unit_price)    AS mispriced_vs_sale_time_interval
FROM transaction_items ti
JOIN transactions t    USING (transaction_id)
JOIN v_items_current c ON c.item_id = ti.item_id
JOIN item_prices p     ON p.item_id = ti.item_id AND p.valid_period @> t.transacted_at;

 line_items_total | priced_off_todays_catalogue | mispriced_vs_sale_time_interval
------------------+-----------------------------+---------------------------------
           180504 |                       86355 |                               0
```

86,355 of 180,504 line items — 47.8% — carry a price that differs from today's catalogue price,
and not one of the 180,504 disagrees with the interval that covered its own sale time. Under the
old single mutable `cost` column this property could only be argued for by mutating the
catalogue inside a rolled-back transaction; here it is a standing fact about the data.

**Totals as a view, not columns.** `v_transaction_totals` computes `total_items_price` and
`total_items_weight_kg` from `transaction_items` on every read. A stored total on
`transactions` would be a second copy of a fact `transaction_items` already holds, and any
path that updated one without the other (a missed trigger, a manual `UPDATE`, a bug) would let
a transaction's header disagree with its own line items. Computing it live means there is
nothing to keep in sync, at the cost of a `SUM()`/`GROUP BY` per query — a reasonable trade at
this data volume, and the first thing to index further if it ever isn't.

**`status` as `TEXT` + `CHECK`, not a Postgres `ENUM`.** Both `members.status` and
`transactions.status` use `TEXT NOT NULL CHECK (... IN (...))`. Widening the allowed set later
— for example, admitting a `'rejected'` member status if Section 2 ever also loads Section 1's
unsuccessful rows — is one `ALTER TABLE ... DROP CONSTRAINT` / `ADD CONSTRAINT` statement. A
Postgres `ENUM` type is a schema object of its own that every column using it depends on;
widening it (`ALTER TYPE ... ADD VALUE`) has historically had transactional restrictions and
touches a type shared across tables, not just the one column that changed. The hedge costs
nothing today and removes a migration headache later.

**Items soft-deleted, `ON DELETE RESTRICT` on the item FK.** Section 3 asks that the Sales
team be able to "remove old items." A hard `DELETE` would either cascade and silently erase
every historical line item that ever referenced the item, or (with `RESTRICT`, which is what
this schema uses) simply fail the moment any history exists — proven directly:

```
DELETE FROM items WHERE item_id = 50;   -- item_id 50 is retired (is_active = FALSE) and has history
ERROR:  update or delete on table "items" violates foreign key constraint
        "item_prices_item_id_fkey" on table "item_prices"
DETAIL:  Key (item_id)=(50) is still referenced from table "item_prices".
```

Two `RESTRICT` foreign keys now guard an item, and the delete is rejected by whichever
Postgres checks first — here the one from `item_prices`. Clearing the price rows does not
open a path through, which is the point:

```
BEGIN;
DELETE FROM item_prices WHERE item_id = 50;
DELETE 3
DELETE FROM items WHERE item_id = 50;
ERROR:  update or delete on table "items" violates foreign key constraint
        "transaction_items_item_id_fkey" on table "transaction_items"
DETAIL:  Key (item_id)=(50) is still referenced from table "transaction_items".
ROLLBACK;
```

`is_active` is what actually implements "remove": Sales sets it `FALSE` (with
`discontinued_at` recording when) and the item stops appearing in listings of sellable
items, without deleting anything a past order still points to. The `CHECK (is_active OR
discontinued_at IS NOT NULL)` constraint keeps the two columns from disagreeing about whether
an item is retired.

**What was deliberately left out.** No payment table, no shipment table, no item categories,
no audit table. Neither "payment" nor "shipping" appears anywhere in
the brief — the only near-matches are inside the words "member*ship*" and
"relation*ship*." A payment table would record a tender method and amount that nothing in the
brief asks for (spending is `SUM(line_price)`, and excluding cancelled/refunded orders is
already `transactions.status`); a shipment table would have to invent every column from
scratch, since Section 1 supplies no address for a member. Item categories and an audit table
are both plausible in a larger system but are not required by
anything in the brief or Section 3, and adding them here would be schema for its own sake
rather than schema for a requirement. Price history is the one item that moved off this list:
`item_prices` exists because the brief's "cost" is a fact with a validity period, and a single
mutable column destroys the prior value on every write. This is recorded explicitly, rather than left implicit,
because a six-table schema can otherwise read as under-scoped instead of as a scoping
decision.

## 5. Indexes

Beyond the indexes Postgres creates automatically for `PRIMARY KEY` and `UNIQUE` constraints
(9 of the 14 shown by `\di+`), five are added explicitly, because Postgres does **not**
auto-index a plain foreign-key column:

| Index | On | Serves |
|---|---|---|
| `idx_members_membership_id` | `members (membership_id)` | Non-unique lookups by the business key, without pretending it's unique |
| `idx_transactions_member_id` | `transactions (member_id)` | Per-member transaction history; also the FK-RESTRICT dependent-row check when a `members` row is deleted |
| `idx_transactions_status_transacted_at` | `transactions (status, transacted_at DESC)` | Status-filtered, recency-ordered scans — e.g. Logistics' pending-transactions worklist |
| `idx_transaction_items_item_id` | `transaction_items (item_id) INCLUDE (quantity)` | See below — kept for a measured latency effect, not for an index-only scan |
| `idx_items_manufacturer_id` | `items (manufacturer_id)` | Per-manufacturer item listings; FK-RESTRICT dependent-row check on `manufacturers` deletes |

Honestly separating what actually helps at this data volume from what is provisioned for
scale: at 706 members and 60,000 transactions, most of these indexes shave milliseconds off
queries that already run in tens of milliseconds. They earn their keep at higher volume more
than they do today — kept because the write cost of an extra B-tree on a table this size is
negligible and the queries they serve (member history lookups, status worklists,
per-manufacturer listings) are exactly the "wide range of business use cases" the brief asks
the schema to anticipate, not just the two required queries in Section 6.

Two indexes were measured with `EXPLAIN (ANALYZE, BUFFERS)` against the seeded data, and the
outcome for each was decided by that measurement rather than by intuition — full detail in
[`queries/RESULTS.md`](queries/RESULTS.md):

- **A provisional covering index, `idx_transaction_items_txn_covering`, was dropped.** It was
  added on the theory that it would make query 1 (top 10 members by spending) an index-only
  scan. Measured: the planner never chose it. At 41,970 of 60,000 (`'completed'`) transactions
  and 180,504 line items, the query touches most of `transaction_items` regardless, so a
  Parallel Seq Scan beats any index path — the planner's plan, buffer count, and execution
  time were identical with and without the index. An index the planner never selects only
  costs write throughput and storage on every insert, so it was removed rather than kept as a
  hedge.
- **`idx_transaction_items_item_id` is kept, but not for the reason its comment originally
  claimed.** It does not give query 2 (top 3 most frequently bought items) an index-only scan
  — that query also computes `COUNT(DISTINCT transaction_id)`, and `transaction_id` is not a
  column in this index, so every probe still visits the heap. What it measurably does instead:
  it hands the planner `item_id`-ordered rows, so the sort the query needs
  (`item_id, transaction_id`) runs as a cheap Incremental Sort per item group. Drop the index
  and the same sort becomes one external merge sort over all 180,504 rows that exceeds
  `work_mem` (4 MB) and spills **~11 MB to disk** — visible directly as `temp read=1,389
  written=1,393` buffers in the `EXPLAIN` output — and execution time rises **~40-55%** (from
  ~127-139ms to ~199-212ms across repeated runs). Buffer *counts* alone look worse with the
  index (a Nested Loop revisits cached pages once per item), but those are shared-buffer cache
  hits, not disk reads; wall-clock time is the signal that matters, and it favours keeping the
  index.

## 6. The queries

Sections 6.1 and 6.2 are the two the brief requires. Section 6.3 is one further query, included
because the brief also asks the database to serve "a wide range of business use cases" — it is
labelled as beyond the requirement, not as a third requirement.

Full `EXPLAIN (ANALYZE, BUFFERS)` output, both required plans in full, and the
verification/reconciliation checks are in [`queries/RESULTS.md`](queries/RESULTS.md). All three
queries below were re-run against a freshly built container; output matched `RESULTS.md` exactly.

### 6.1 Query 1 — top 10 members by spending *(required)*

[`queries/01_top_10_members_by_spending.sql`](queries/01_top_10_members_by_spending.sql)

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

These totals sum the generated `line_price` (`quantity * unit_price`), and `unit_price` is
now the price snapshotted from `item_prices` at each order's own `transacted_at` (Section 4)
rather than a single mutable `items.cost` — every figure above moved accordingly when
`item_prices` replaced that column, and was re-measured against a live run for this task
(`queries/RESULTS.md`).

"Spending" is read as completed orders only (`status = 'completed'`) — a pending order isn't
money spent yet, and a cancelled or refunded one never became money spent.

**The plan sequential-scans `transaction_items` and `transactions`, and that is the correct
plan, not a compromise.** The `completed` filter still keeps 70% of transactions (41,970 of
60,000), and there is no selective predicate on `transaction_items` itself — the query joins
against essentially all of it either way. A Parallel Seq Scan reading the table once, in
physical order, beats any index-driven random-access alternative when that much of the table
is going to be touched regardless. This was verified, not assumed: a provisional covering
index was built and measured (Section 5), and the planner never chose it even when it existed.
No `enable_seqscan = off` or similar planner override was used anywhere to force a particular
plan shape or make this one look more deliberate than it is — the plan shown is what Postgres's
cost-based planner picked on its own against real statistics (`ANALYZE` was run before every
measurement in `RESULTS.md`).

### 6.2 Query 2 — top 3 most frequently bought items *(required)*

[`queries/02_top_3_most_frequently_bought_items.sql`](queries/02_top_3_most_frequently_bought_items.sql)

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

```
 item_id |    sku    |       item_name        | units_sold | order_count
---------+-----------+------------------------+------------+-------------
     105 | SKU-00105 | Pulse Vacuum 205       |       2080 |         676
      58 | SKU-00058 | Meridian Mouse 158     |       2071 |         672
     110 | SKU-00110 | Drift Running Shoe 210 |       2069 |         681
(3 rows)
```

"Frequently bought" is ambiguous between total units sold and how many distinct orders
included the item — a single 50-unit order and 50 separate 1-unit orders move the same volume
but are different buying patterns. Both are reported; `units_sold` (`SUM(quantity)`) is the
ranking column, `order_count` is shown alongside rather than picking one silently and hiding
the other. The three ranks differ under the two measures here too (item 186 has the fewest
units of the three but the most distinct orders), which is exactly the ambiguity made visible
instead of hidden.

The plan is a Nested Loop over `items` (200 rows, via `items_pkey`) probing
`idx_transaction_items_item_id` per item, feeding an Incremental Sort and a
`GroupAggregate` — see Section 5 for why that index is kept and what it actually buys.

### 6.3 Query 3 — price-change impact on demand *(beyond the brief's two)*

[`queries/03_price_change_impact.sql`](queries/03_price_change_impact.sql)

The brief asks for two queries and, separately, for a schema that serves a wide range of business
use cases. This query exists to show what that second instruction bought: it is the question the
schema **could not answer at all** while price was a single mutable `items.cost` column, because
an `UPDATE` destroyed the previous price and left nothing to compare against.

For each of the 300 price changes in the catalogue, it compares units sold in the 90 days before
against the 90 days after, counting completed transactions only:

```
 item_id |    sku    |        item_name     | old_price | new_price | price_change_pct | units_before | units_after | units_change_pct
---------+-----------+----------------------+-----------+-----------+------------------+--------------+-------------+------------------
     135 | SKU-00135 | Fable Camera 235     |    257.36 |    216.00 |            -16.1 |          171 |         285 |             66.7
     143 | SKU-00143 | Vertex Kettle 243    |    442.43 |    498.91 |             12.8 |          158 |         261 |             65.2
     115 | SKU-00115 | Fable Camera 215     |    351.75 |    393.96 |             12.0 |          187 |         286 |             52.9
     182 | SKU-00182 | Nimbus Toaster 282   |     23.16 |     19.44 |            -16.1 |          188 |         286 |             52.1
       6 | SKU-00006 | Halo Drill 106       |    178.51 |    149.82 |            -16.1 |          184 |         268 |             45.7
```

Two honest caveats, both recorded in [`assumptions.md`](../assumptions.md):

- **The demand response here is not a real elasticity signal.** The seed's transaction volumes are
  random and independent of price, so a price cut and a demand rise co-occurring above is
  coincidence, not causation. What the query demonstrates is that the *question is now
  answerable* — the data to ask it exists. Real elasticity needs real sales behaviour.
- **The 90-day windows assume repricings are at least 180 days apart** (S2.26), otherwise one
  order could fall in two windows and be counted twice. The seed's tightest gap is 182 days
  12 hours — a 2.5-day margin — and this is assumed, not enforced in SQL.

It is ordered by demand response rather than by price-change magnitude: the seed draws from a
small fixed set of multipliers, so ranking by price change returned twenty rows that all showed
the same percentage and hid the very variable the query is named for.

## 7. Seed data

There is no sales data anywhere in the brief's inputs — without generating some, both required
queries would ship untested and return zero rows. `initdb/03_seed_sales.sql` manufactures a
synthetic catalogue and transaction history; `initdb/02_seed_members.sql` loads Section 1's
real output unmodified.

- **`members` is real, not generated.** `seed/members.csv` is a verbatim copy of
  `section1_data_pipeline/data/successful/successful_20260723T1000.csv` — Section 1's actual
  output for that batch, 706 rows.
- **Everything else is synthetic and deterministic.** `SELECT setseed(0.42)` fixes the
  session's `random()` stream as the first statement in the seed file, so every `random()` call
  afterward is reproducible. Every draw is computed from `generate_series()` in a single serial
  scan rather than by re-scanning a real table (whose physical row order isn't guaranteed to
  match insertion order), and parallel workers are disabled for the seeding session (each
  parallel worker gets its own independent `random()` stream, which would silently break
  determinism). Timestamps are anchored to a fixed constant
  (`TIMESTAMPTZ '2026-07-23 12:00:00+00'`), never `now()`.
- **Determinism was checked independently during this task**, not just asserted: two
  independent `docker build --no-cache` runs were built and seeded in this session, and a
  content checksum over every `transaction_items` row joined to its parent transaction
  (`transaction_item_id, member_id, transaction_id, item_id, quantity, unit_price,
  unit_weight_kg`, ordered by `member_id, transaction_item_id` for a deterministic tiebreak —
  see Section 8) came back identical across both — `bbd3892b28e208cc91b48e02b21fef80`.
  `RESULTS.md` documents the same determinism check via row counts and full query output.
- **Row counts** (verified against the running container during this task): 40 manufacturers,
  200 items, 706 members, 60,000 transactions, 180,504 transaction line items. Transaction
  status mix: 70% completed / 15% pending / 10% cancelled / 5% refunded (41,970 completed of
  60,000 in the actual generated data). The 10 best-selling items (by line-item count) are
  retired (`is_active = FALSE`) after seeding specifically so at least one soft-deleted item
  has real transaction history behind it — see Section 4's `ON DELETE RESTRICT` proof, which
  uses exactly this kind of row.

## 8. Verification

Every check below was re-run against a running instance of this database during this task,
not copied forward from an earlier session.

**Membership count and collision.**

```sql
SELECT count(*), count(DISTINCT membership_id) FROM members;
--  706 |     705
```

706 members, 705 distinct `membership_id` values — the `Williamson_2b72a` collision
(Section 4) confirmed directly against the loaded data.

**Price-snapshot proof.** Shown in full in Section 4, directly from the seeded data with
nothing mutated: 86,355 of 180,504 line items carry a `unit_price` that differs from the
price `v_items_current` sells that item for today, and 0 of 180,504 differ from the
`item_prices` interval that covered their own `transacted_at`.

**FK `RESTRICT` proof.** Shown in full in Section 4: `DELETE FROM items WHERE item_id = 50`
(a retired item with transaction history) is rejected by the database with a foreign-key
violation, not silently allowed or cascaded. Two constraints protect that row and Section 4
shows both firing in turn — `item_prices_item_id_fkey` first, then
`transaction_items_item_id_fkey` once the price rows are cleared.

**No regression from moving price out of `items`.** Dropping `items.cost` is the kind of change
that breaks things far from where it happened, so the blast radius was checked explicitly against
a clean rebuild rather than assumed:

| Check | Result |
|---|---|
| Schema objects | 6 tables, 3 views; `items` has no `cost` column; all 5 named indexes present |
| Row counts | 40 manufacturers · 200 items · 500 item prices · 706 members · 60,000 transactions · 180,504 line items |
| Pre-existing views | `v_transaction_totals` and `v_member_profile` both still return correct rows — neither ever referenced `items.cost` |
| Brief's four item attributes | all four resolve together in `v_items_current` |
| Brief's four transaction attributes | all four resolve together in `v_transaction_totals` |
| Required queries | Query 1 re-measured; Query 2 output byte-identical to `queries/RESULTS.md` |
| Data integrity | 0 mispriced line items, 0 unpriced items, 0 line items outside a covering interval |
| Design 1 grants | Logistics and Analytics keep every pre-existing grant; Logistics' weight access is untouched (weight never lived on the moved column) |
| Design 1 proof suite | `33 passed`, exit 0 |

Logistics is the team most worth checking here, because the brief scopes it to "the weight of the
total items bought". Weight was never the column that moved: it remains on `items.weight_kg`, is
snapshotted on `transaction_items.unit_weight_kg`, and is summed in
`v_transaction_totals.total_items_weight_kg`. Logistics is therefore unaffected, and is
deliberately granted nothing on `item_prices` or `v_items_current` — price is not weight.

**Determinism checksum.** Reproducible by anyone with Docker:

```bash
docker build --no-cache -t section2-sales-db .
docker run -d --name sales-db-verify -p 5432:5432 section2-sales-db
# wait for the second "database system is ready to accept connections" log line (Section 2)
docker exec -e PGPASSWORD=sales_admin_dev_only sales-db-verify psql -U sales_admin -d sales -tAc "
SELECT md5(string_agg(t::text, '' ORDER BY member_id, transaction_item_id))
FROM (
    SELECT ti.transaction_item_id, member_id, transaction_id, item_id, quantity, unit_price, unit_weight_kg
    FROM transaction_items ti JOIN transactions t2 USING (transaction_id)
) t
"
```

`ORDER BY member_id` alone is not enough to make this deterministic: 180,504 line items
over 706 members average ~256 rows per `member_id` (confirmed: 180504 / 706 = 255.7), and
Postgres does not guarantee a tiebreak order among rows that sort equal. `transaction_item_id`
is the table's own primary key, unique across all 180,504 rows, so adding it as a second sort
key removes every tie and makes the ordering — and therefore the checksum — deterministic by
construction, not just by observation.

Expected output: `bbd3892b28e208cc91b48e02b21fef80` — obtained from two separate `--no-cache`
builds during this task and matched both times.
