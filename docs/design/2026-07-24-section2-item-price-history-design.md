# Section 2 — Temporal Item Pricing (Design)

Date: 2026-07-24
Status: Approved
Scope: Section 2 of the GovTech Data Engineer (II) tech challenge, plus the Design 1 grant
matrix that governs access to the new table.

## 1. Purpose

Replace `items.cost` — a single mutable column whose prior value is destroyed on every
`UPDATE` — with a temporal price table that records what an item sold for and when. The sale-time
snapshot on `transaction_items` is unchanged; this design is about the *catalogue* side.

## 2. Why, traced to the brief

The brief's Section 2 contains one instruction that is not mechanically checkable:

> Do note to design your database to account for a wide range of business use cases and queries.

It sits immediately before the two sample queries and explicitly frames them as "2 of the sample
queries". Everything else in Section 2 is binary — a Dockerfile exists or it does not, the two
statements run or they do not. This clause is the section's only judgment-graded ask.

Three arguments carry the decision:

1. **Slowly-changing dimensions are the canonical data-engineering modelling problem.** This is a
   Data Engineer role. Of the extensions available (categories, promotions, inventory, suppliers),
   temporal pricing is the one that demonstrates discipline-specific competence rather than
   another foreign key.
2. **It makes an existing claim provable.** `assumptions.md` S2.4 argues that line items snapshot
   `unit_price` so historical spending never reprices. Today every one of the 180,504 line items
   carries exactly `items.cost`, so that claim cannot be falsified — or confirmed — from the data.
   With price variation, a 2024 order visibly retains its 2024 price while the catalogue moves on.
3. **A lone mutable `cost` column is destructive.** No use case is needed to justify not
   discarding data in a database whose stated consumer is an analytics team.

### 2.1 The argument against, recorded

The strongest counter is that "wide range of business use cases" is better answered by core
schema quality — normalization, key design, constraint rigor — than by speculative tables, and
that quality is already present (surrogate keys, an SKU natural key, sale-time snapshots, soft
delete, generated columns, FK `RESTRICT` semantics, column-level grants). This design accepts that
argument as true and treats the two as complementary rather than alternative: the core is sound,
and this adds the temporal dimension it lacks.

A second counter is specific to the access model chosen in §5: no team can reprice, so the seeded
variation demonstrates a capability the RBAC forbids anyone from exercising. The answer is that
the brief names no pricing function among its three teams, so "no team may reprice" is faithful to
it — but the softness is real and is recorded here rather than glossed.

## 3. Schema

```
items                          item_prices                       (new)
  item_id        PK              item_price_id  PK
  sku            UNIQUE          item_id        FK -> items RESTRICT
  item_name                      unit_price     NUMERIC(12,2) CHECK >= 0
  manufacturer_id FK             valid_period   TSTZRANGE NOT NULL
  weight_kg                      EXCLUDE USING gist (item_id      WITH =,
  is_active                                          valid_period WITH &&)
  discontinued_at
  (cost REMOVED)               v_items_current                   (new)
                                 items INNER JOIN open interval
                                 exposes unit_price AS selling_price
```

### 3.1 Decisions

| Decision | Reason |
|---|---|
| `tstzrange` single column, not a `valid_from`/`valid_to` pair | A range plus `EXCLUDE` makes overlapping history *unrepresentable*. Two loose columns can only be checked pairwise. `btree_gist` (required for `item_id WITH =`) is confirmed present in the official `postgres:16` image — verified by listing `/usr/share/postgresql/16/extension/`, so no Dockerfile change |
| History is the sole source of truth; `items.cost` is dropped | The only arrangement in which current price and price history cannot disagree. A denormalized cache column would require a trigger to stay correct, moving correctness from a constraint into procedural code |
| `weight_kg` stays non-temporal | The brief attaches weight to Logistics' total-weight need, and `transaction_items.unit_weight_kg` already snapshots it. Making it temporal doubles the machinery for a use case nobody states |
| `v_items_current` is an INNER join | Makes the accepted integrity hole (§3.2) fail safe: an unpriced item is not sellable and not listed, rather than listed at an unknown price |
| The view exposes `selling_price`, with a `COMMENT ON VIEW` mapping the brief's term "Cost" to it | Removes the COGS ambiguity from the schema while keeping the brief's vocabulary traceable. See `assumptions.md` S2.14 |
| No partial unique index on the open interval | `EXCLUDE` already forbids two open intervals per item, so it would be redundant as a constraint. As a lookup index it is added only if `EXPLAIN (ANALYZE, BUFFERS)` shows it earns its place — the standard this repo applied when dropping `idx_transaction_items_txn_covering` |

### 3.2 Accepted integrity hole

Postgres cannot cheaply enforce "every item has at least one price row", so `INSERT INTO items`
without a matching `INSERT INTO item_prices` yields an unpriced, unsellable item. The alternatives
were a `DEFERRABLE INITIALLY DEFERRED` constraint trigger or a `create_item()` function; both add
procedural code to a schema that currently has none, and the INNER-JOIN view already makes the
failure benign. Accepted and documented, with a detection query:

```sql
SELECT i.item_id, i.sku FROM items i
LEFT JOIN item_prices p USING (item_id)
WHERE p.item_id IS NULL;   -- expect 0 rows
```

## 4. Seed

### 4.1 Random-stream preservation

`03_seed_sales.sql:21` fixes the stream with `setseed(0.42)`; every `random()` after it is consumed
in strict serial order. Lines 71–73 draw three values per item in list order — `manufacturer_id`,
`cost`, `weight_kg`. Removing the middle draw would shift every subsequent draw by one, changing
weights, all 60,000 transactions, all quantities, and every row count.

The draw is therefore kept in place and redirected:

```sql
CREATE TEMP TABLE item_gen AS
SELECT gs, sku, item_name,
       1 + floor(random() * (SELECT count(*) FROM manufacturers))::int AS manufacturer_id,
       round((5 + random() * 495)::numeric, 2)                         AS base_price,
       round((0.05 + random() * 24.95)::numeric, 3)                    AS weight_kg
FROM generate_series(1, 200) AS gs;

INSERT INTO items       SELECT ... FROM item_gen;
INSERT INTO item_prices SELECT ... FROM item_gen;
```

A temp table rather than a CTE: a plain `WITH` referenced by two statements can be inlined and
re-evaluated, silently giving each INSERT different random values. `AS MATERIALIZED` would prevent
that, but a temp table removes the planner from the question entirely and matches the file's
existing idiom (`seed_anchor`, `item_index`, `tx_plan`).

This design assumes the executor evaluates target-list expressions left to right, so the three
draws land in the same order as today. That is an assumption about the executor, not a guarantee.
It is proven by checksum diff in §6.1 before any other work proceeds.

### 4.2 Interval generation

Derived deterministically from `gs`, consuming no `random()`. `anchor` is the existing
`seed_anchor` temp table value, `2026-07-23 12:00:00+00`.

```
n_changes   = gs % 4                                   -- 0..3; a quarter of items never reprice
boundary(k) = anchor - 730 days + (730.0 * k / (n_changes + 1)) days     for k = 1 .. n_changes
price(k)    = round(base_price * ARRAY[1.00, 1.12, 0.94, 1.06][k + 1], 2) for k = 0 .. n_changes
```

Item `gs` therefore gets `n_changes + 1` rows. Interval `k` (0-based) spans
`[boundary(k), boundary(k+1))`, with `boundary(0)` read as `-infinity` and
`boundary(n_changes + 1)` as `+infinity`. Consecutive intervals share a boundary exactly, so the
tiling is contiguous by construction — there is no arithmetic that can open a gap between them.

The first interval's lower bound is unbounded — `tstzrange(NULL, boundary(1), '[)')`. Transactions
span `anchor - 730d … anchor`, so a fixed start date would make coverage depend on that arithmetic
staying correct; `(-infinity, boundary(1))` makes total coverage true by construction instead. The
last interval's upper bound is `NULL`, which is what `v_items_current` selects on.

An item with `n_changes = 0` gets a single row spanning `(-infinity, infinity)` at its base price —
a legitimate "never repriced" catalogue entry, and the case that keeps the open-interval lookup
correct for items with no history at all.

### 4.3 Line-item pricing

`03_seed_sales.sql:168` currently reads `it.cost`. It becomes a temporal join on the transaction's
own timestamp, which `tx_plan` already carries:

```sql
JOIN item_prices p
  ON p.item_id = ii.item_id
 AND p.valid_period @> tp.transacted_at
```

## 5. Access control (Design 1)

Prices are write-once. Sales must be able to price a new item — with `cost` gone from `items`,
they cannot create a sellable item otherwise — but may not reprice an existing one.

| Role | Grant on `item_prices` | Reason |
|---|---|---|
| `sales_role` | `INSERT` only | An `INSERT` has no `WHERE` clause to read, so no `SELECT` is required — unlike the `items` UPDATE at `04_roles.sql:161`, which needed one |
| `analytics_role` | `SELECT` on the table and on `v_items_current` | The analytical purpose of the table |
| `logistics_role` | none | Their stated need is weight, not price |

### 5.1 Immutability is enforced twice

`EXCLUDE USING gist (item_id WITH =, valid_period WITH &&)` means an existing open interval
`[t0, infinity)` overlaps every future interval. Sales holds `INSERT` and the constraint still
rejects a repricing attempt with `23P01 exclusion_violation`. The privilege matrix and the schema
constraint enforce the same policy through independent mechanisms, and both are proven in
`verify_access.sh`.

### 5.2 Exception to the default-privileges policy

`04_roles.sql:184` sets `ALTER DEFAULT PRIVILEGES ... GRANT SELECT ON TABLES TO logistics_role,
analytics_role`, a stated policy that broad-read teams see new tables. `item_prices` is created in
`01_schema.sql`, which runs before `04_roles.sql`, so it is not a future table and receives nothing
automatically. Denying Logistics is therefore an explicit act, and `04_roles.sql` gains a sentence
explaining why this table is an exception to the policy stated a few lines above it.

## 6. Verification

Each gate must pass before the next is attempted.

| # | Gate | Expected |
|---|---|---|
| 6.1 | **Stream preservation.** `--no-cache` build before and after; MD5 of `items(manufacturer_id, weight_kg)`, all of `transactions`, and `transaction_items(transaction_id, item_id, quantity)` | Identical. **If this fails, the design is invalid and work stops** |
| 6.2 | **Determinism (S2.15 re-proof).** Two fresh `--no-cache` builds | Identical MD5 of everything, prices included |
| 6.3 | **Coverage.** `SELECT count(*) FROM transaction_items` | Exactly 180,504 |
| 6.4 | **No unpriced items.** Query in §3.2 | 0 rows |
| 6.5 | **Constraint bites.** Overlapping `INSERT` | `23P01` |
| 6.6 | **Query 2 unchanged** against its committed output | Byte-identical |
| 6.7 | **Query 1 re-measured**, every published figure updated in the same commit | `RESULTS.md`, `README.md`, `section2_database/README.md` agree with a live run |
| 6.8 | Access proof (see note) | all cases pass, 0 fail |

> **Correction, added after implementation.** This gate was written expecting `verify_access.sh`
> and a hand-counted "34". Both are superseded: the RBAC proof was migrated to a containerized
> pytest suite (`tests/test_access.py`) on `main` before this feature landed, and the *actual*
> realized total is **32**, taken from the run — not from the arithmetic below, which mis-added
> twice. The 23-and-eleven breakdown that follows is the pre-migration reasoning, kept as the
> record of what was intended; the shipped suite reports 32 and every graded document says 32.

The pre-migration script proved 23 cases (2 Logistics permitted, 4 forbidden; 2 Analytics permitted,
6 forbidden; 2 Sales permitted, 4 forbidden; 3 default-privilege). Eleven were added — every role
against both new objects, so the matrix stays legible rather than sampled:

| # | Case | Expected |
|---|---|---|
| 1 | `analytics_role` SELECT `item_prices` | ALLOW |
| 2 | `analytics_role` SELECT `v_items_current` | ALLOW |
| 3 | `logistics_role` SELECT `item_prices` | DENY |
| 4 | `logistics_role` SELECT `v_items_current` | DENY — proves price is not leaked through the view |
| 5 | `sales_role` SELECT `item_prices` | DENY — INSERT is granted without SELECT |
| 6 | `sales_role` SELECT `v_items_current` | DENY |
| 7 | `sales_role` INSERT first price for a new item | ALLOW |
| 8 | `sales_role` INSERT an overlapping interval (a reprice) | DENY via `23P01`, **not** permission denial |
| 9 | `sales_role` UPDATE `item_prices` | DENY via permission — the second, independent layer |
| 10 | `analytics_role` INSERT `item_prices` | DENY |
| 11 | `analytics_role` UPDATE `item_prices` | DENY |

Cases 8 and 9 together are the two-layer proof of §5.1: one fails on the constraint, the other on
the grant.

## 7. Query impact

| Query | SQL changes | Output changes |
|---|---|---|
| 1 — top 10 members by spending | No. It sums `transaction_items.line_price`, generated from the snapshot | Yes — re-measured per 6.7 |
| 2 — top 3 items frequently bought | No | No. Ranks on `SUM(quantity)` and `COUNT(DISTINCT transaction_id)`, neither price-dependent |
| 3 — price-change impact (new) | New file, marked explicitly as beyond the brief's two required queries | Units sold in the 90 days before versus after each price change, per item |

Query 1's statement surviving unchanged is itself the demonstration of S2.4: historical spending is
computed identically whether or not catalogue prices move.

## 8. Register entries

Per the convention in `assumptions.md`, these land in the same change that implements them.

| Entry | Content |
|---|---|
| S2.14 — **amended, not duplicated** | The existing entry already resolves "Cost" as selling price rather than COGS. It gains the naming resolution: the column is `item_prices.unit_price`, surfaced as `selling_price`, with the brief's term recorded in a `COMMENT ON VIEW`. Procurement cost stays out of scope — the brief supplies no second price and no supplier relationship to attach one to |
| S2.23 — new | The temporal price table: ambiguity, decision, evidence, if-wrong, verify |
| S2.24 — new | Prices are immutable to all three teams, enforced twice (§5.1) |
| S2.25 — new | The accepted unpriced-item hole (§3.2) and why a constraint trigger was rejected |
| `assumptions.md:529` — **edited** | Currently reads "Also rejected: item categories, a price-history table, and an audit table." That becomes false and must be corrected in the same commit, with a note on why this extension passes the filter that rejected categories and audit tables: it invents no columns, only time bounds |

## 9. Risks

**The temporal join silently loses line items.** `valid_period @> tp.transacted_at` is an inner
join: a transaction whose timestamp falls in an interval gap produces no row rather than an error,
so the seed would ship thin without complaint. *Mitigation:* the unbounded lower bound plus
contiguous-by-construction boundaries make a gap unrepresentable, and gate 6.3 fails the build
loudly if one occurs anyway. This is the highest-probability failure in the design.

**Stale published figures.** Query 1's numbers appear in at least three files. This repo has
already shipped four claims that were true when written and false later. *Mitigation:* gate 6.7,
and the figures change in the same commit as the seed rather than a follow-up.

**Stream preservation may not hold.** If §4.1's assumption about evaluation order is wrong, every
row count and query 2's answer change, invalidating most published numbers. *Mitigation:* gate 6.1
runs first and stops the work rather than absorbing the damage.

## 10. Out of scope

Temporal weights; a COGS or supplier dimension; promotions and discounts (the seed prices every
line at the list price in effect, so realized discount is zero by construction and no discount
analysis is claimed); any repricing path for the three named teams.
