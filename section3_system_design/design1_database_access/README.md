# Section 3, Design 1 — Database Access Strategy

A least-privilege role scheme for the Section 2 sales database, applied to a running
container and proven with real `psql` sessions and real Postgres error text — not just
written down. DDL: [`section2_database/initdb/04_roles.sql`](../../section2_database/initdb/04_roles.sql).
Proof: [`tests/test_access.py`](tests/test_access.py), captured output in
[`VERIFICATION.md`](VERIFICATION.md).

## 1. The brief

Three teams need access to the Section 2 database (`README.md`, Section 3 / Design 1):

| Team | Needs | Must not |
|---|---|---|
| Logistics | Sales details, particularly total weight bought; update completed transactions | Reassign an order to a different member |
| Analytics | Analyse sales and membership status | Update any table |
| Sales | Add new items; remove old items | — |

## 2. Role structure

Permissions live on three `NOLOGIN` **group roles**; a `LOGIN` **service-account role** per
team inherits them by membership (assumptions.md S3.1). One login role is created per team
here, standing in for however many real people/services that team actually has — a real
rollout adds more `IN ROLE` members, never a second copy of the grants.

```
logistics_role (NOLOGIN, holds grants)  <── logistics_svc (LOGIN)
analytics_role (NOLOGIN, holds grants)  <── analytics_svc (LOGIN)
sales_role     (NOLOGIN, holds grants)  <── sales_svc     (LOGIN)
```

This makes the grant matrix below the single unit of review. Onboarding or offboarding a
person is `GRANT logistics_role TO new_hire;` / `REVOKE logistics_role FROM leaver;` — nobody
has to re-derive what privileges someone should have, and nobody has to touch a `GRANT`
statement to change who has access.

## 3. Grant matrix

| Role | Object | Privilege | Serves |
|---|---|---|---|
| `logistics_role`, `analytics_role`, `sales_role` | `DATABASE sales` | `CONNECT` | Baseline — `PUBLIC` has this revoked |
| `logistics_role`, `analytics_role`, `sales_role` | `SCHEMA public` | `USAGE` | Makes the table grants below reachable at all |
| `logistics_role` | `manufacturers`, `items`, `transactions`, `transaction_items` | `SELECT` | "Get the sales details" |
| `logistics_role` | `v_transaction_totals` | `SELECT` | "…particularly the weight of the total items bought" |
| `logistics_role` | `complete_transaction(bigint)` | `EXECUTE` | Atomically changes only `pending → completed`; direct table updates remain denied |
| `logistics_role` | `item_prices`, `v_items_current` | *(none)* | Their stated need is weight, and price is not weight — see §4 |
| `analytics_role` | `manufacturers`, `items`, `transactions`, `transaction_items` | `SELECT` | "Perform analysis on the sales…" |
| `analytics_role` | `v_transaction_totals` | `SELECT` | Sales-side analysis |
| `analytics_role` | `v_member_profile` (new view) | `SELECT` | "…and membership status"; no name, email, mobile, raw birthday or `membership_id` — only `member_id`, derived `age`, `above_18`, `status`, `joined_at` |
| `analytics_role` | `item_prices`, `v_items_current` | `SELECT` | Price-over-time analysis; the reason the table exists |
| `analytics_role` | `members` | *(none)* | No column, no row, no privilege of any kind |
| `sales_role` | `items` | `INSERT` | "Update database with new items" |
| `sales_role` | `items` | `UPDATE (is_active, discontinued_at)` | "Remove old items from database" (soft delete) |
| `sales_role` | `items` | `SELECT (item_id, sku, item_name, is_active, discontinued_at)` | Lets the `UPDATE`'s `WHERE` clause resolve — see §4 |
| `sales_role` | `items` | *(no `DELETE`)* | Would fail on every item with sales history — see §4 |
| `sales_role` | `item_prices` | `INSERT` | Price lives here, not on `items`, so a new item is unsellable without it — see §4 |
| `sales_role` | `item_prices` | *(no `SELECT`, no `UPDATE`, no `DELETE`)* | Makes prices write-once — see §4 |
| `sales_role` | everything else | *(none)* | Sales' stated needs are scoped to the catalogue only |
| All team roles | future tables in `public` | *(none by default)* | New data must pass an explicit owner/security review before any grant |
| `PUBLIC` | `SCHEMA public`, `DATABASE sales` | *(all revoked)* | Nobody gets anything by default |

No role gets `CREATE` on `public`. Verified: all three service accounts are refused
`CREATE TABLE` with `permission denied for schema public`.

## 4. Reasoning for the non-obvious choices

### A constrained completion function for Logistics

The brief allows Logistics to mark work completed, not to choose arbitrary lifecycle states.
`complete_transaction(bigint)` is a `SECURITY DEFINER` function with a fixed safe search path
that performs only `pending → completed` and sets the timestamp atomically. Logistics receives
`EXECUTE` on that function and no direct `UPDATE` on the table, so it cannot cancel, refund,
backdate, reassign, or partially update an order.

### Analytics reads membership status through a view, never `members` directly

"Perform analysis on the sales and membership status" needs `status` — it does not need
`email`, `mobile_no`, or `date_of_birth`. Granting `SELECT` on `members` would hand an
analytics account the full contact set to answer a question that never touches it (S3.3). A new
view, created in `04_roles.sql` (not in `01_schema.sql` — it's a Section 3 object, not a
Section 2 one):

```sql
CREATE VIEW v_member_profile AS
SELECT member_id,
       EXTRACT(YEAR FROM age(DATE '2026-07-23', date_of_birth))::int AS age,
       above_18, status, joined_at
FROM members;
```

`analytics_role` is granted `SELECT` on the view and **nothing at all** on `members` — no
row, no column, no privilege. `SELECT email FROM members` as `analytics_svc` fails with
`permission denied for table members`, not a column-level error, because there is no grant of
any kind to partially satisfy.

`analytics_role`'s other tables (`manufacturers`, `items`, `transactions`,
`transaction_items`) are granted directly, not through views — none of them identifies a
person, so there is nothing a view would need to hide. Only the members-facing path is
view-only.

The view withholds every direct contact detail (`email`, `mobile_no`), both name columns
(`first_name`, `last_name`), and the raw `date_of_birth`. In place of the birthday it exposes
**`age`** in completed years, computed as of a fixed date (`2026-07-23`, the members'
`joined_at` / seed anchor) rather than `now()`, so the column is deterministic and lets an
analyst band by age group without ever seeing a birthday.

**No direct identifier reaches Analytics through this view — and specifically no name.**
`first_name`, `last_name`, `email`, `mobile_no` and the raw `date_of_birth` are all unselected,
and so is `membership_id`: because it is `<last_name>_<hash>` by the brief's construction,
exposing it would leak the surname the name-column removal is meant to protect. With it gone, no
column returns a name and the surname is not recoverable from anything the view exposes.
`membership_id` was safe to drop because Analytics joins to `transactions` on the surrogate
`member_id`, not on the business key.

**It is still not described as "PII-free", deliberately.** What remains — `member_id` and `age` —
are quasi-identifiers: `member_id` is a pseudonym that maps back to a person only through the
`members` base table, which Analytics cannot read, and age narrows a population. So this is strong
pseudonymisation, not formal anonymisation, and the docs say exactly that rather than overclaiming.
The honest, verifiable statement is narrower and true: no direct identifier, and no name, leaves
the view.

### Sales retires items with `UPDATE`, never `DELETE`

`items.item_id` is referenced from `transaction_items` with `ON DELETE RESTRICT`
(`01_schema.sql`) — a deliberate Section 2 choice that a hard delete of a sold item must fail
rather than orphan or silently erase historical line items. The seed carries exactly this
case: 10 of 200 items are retired (`is_active = false`) and every one of them still has
transaction history. Granting `DELETE` to Sales would hand them a privilege that fails on
precisely the items they're most likely to target — the ones that have actually sold. Instead
Sales gets `UPDATE (is_active, discontinued_at)`: `is_active = false` is "removed" from every
listing of sellable items, `discontinued_at` records when, and nothing referencing the item is
ever touched. `DELETE FROM items WHERE item_id = 50` (a retired item with history) as
`sales_svc` fails with `permission denied for table items` — Sales is refused at the privilege
layer before the FK would even get a chance to reject it (see `VERIFICATION.md` for why that
distinction is worth spelling out).

### Sales also needs a narrow `SELECT`, discovered empirically

Postgres requires `SELECT` privilege on any column read by an `UPDATE`'s `WHERE` clause,
independently of `UPDATE` privilege on the columns being written. This was not obvious from
the brief and was found by testing, not by reading documentation in the abstract: with only
`INSERT` and `UPDATE (is_active, discontinued_at)` granted, `UPDATE items SET is_active =
false WHERE sku = '…'` failed with `permission denied for table items` until a column-level
`SELECT` was added. The grant is kept to the minimum that lets Sales locate and check the item
it's retiring — `item_id`, `sku`, `item_name` to find the row, `is_active`, `discontinued_at`
to see its current state — deliberately excluding `weight_kg` and `manufacturer_id`, neither
of which "remove old items" needs to read.

### Prices are write-once, and two independent mechanisms say so

Catalogue price lives in `item_prices` — one row per validity interval — rather than in a
mutable column on `items`. Sales must be able to price a *new* item, or it could not create a
sellable one at all, so it holds `INSERT`. It holds nothing else, and the effect is that **no
team can change an existing price**:

| Attempt as `sales_svc` | Refused by | SQLSTATE |
|---|---|---|
| `UPDATE item_prices SET unit_price = …` | the grant matrix — no `UPDATE` was granted | `42501` |
| `INSERT` a second interval overlapping the open one (i.e. a reprice) | the `EXCLUDE USING gist` constraint in the schema | `23P01` |

The second row is the interesting one: Sales *passes* the privilege check, because it genuinely
holds `INSERT`. PostgreSQL evaluates ACLs before constraints, so the statement is stopped by the
schema rather than by the grant — which means the write-once property does not depend on the
grant matrix being right. Two independent mechanisms enforce one policy, and
`test_sales_reprice_and_update_denied_for_different_reasons` asserts both SQLSTATEs separately
so the suite fails if they ever collapse into one.

Sales gets no `SELECT` on `item_prices`: an `INSERT` has no `WHERE` clause to resolve, so unlike
the `items` case above, no read privilege is required.

The brief names no pricing function among its three teams, so repricing is left as an owner
operation rather than modelled as a fourth role.

### Logistics is denied price, deliberately

`item_prices` and `v_items_current` are the one place the `ALTER DEFAULT PRIVILEGES` rule below
does *not* reach Logistics — and that is intentional, not an oversight of the default. Both
objects are created in `01_schema.sql`, which runs *before* `04_roles.sql`, so they were never
"future" tables and the default grant never applied to them. Withholding them is the
least-privilege reading of the brief: Logistics is scoped to "the weight of the total items
bought", and weight never moved — it is still `items.weight_kg`, still snapshotted on
`transaction_items.unit_weight_kg`, still summed in `v_transaction_totals.total_items_weight_kg`.
Price is not weight, so Logistics does not get it, and the suite proves the denial on both objects.

### Sequences: checked, and correctly absent

The task calls out granting sequence `USAGE` "only where a role actually inserts." Tested
directly: `items.item_id` is `GENERATED ALWAYS AS IDENTITY`, and a role holding only
table-level `INSERT` succeeded inserting a new item with **no** sequence grant at all —
identity columns generate their value internally without a sequence-privilege check on the
inserting role, unlike a hand-rolled `serial` + `nextval()`. No `GRANT ... ON SEQUENCE`
statement appears in `04_roles.sql`; that's the tested answer, not an oversight.

## 5. What was deliberately omitted, and why

- **Row-level security (S3.6).** Considered and rejected. Every requirement in the brief
  partitions access by *columns and verbs* (Logistics: which columns of `transactions` it can
  write; Analytics: which columns of `members` it can read at all; Sales: which verb on
  `items`), never by *rows* — no team needs to see only some transactions, some members, or
  some items and not others. `GRANT`/`REVOKE` already expresses the whole requirement. Adding
  RLS policies on top would be policy surface enforcing nothing, and a maintenance burden with
  no corresponding brief clause. Recorded so the absence reads as a decision, not a gap.
- **No `DELETE` anywhere, for anyone, except the schema owner.** Logistics doesn't need it
  (services, doesn't create or remove orders). Analytics doesn't need it (read-only by the
  brief's own words). Sales' apparent need ("remove old items") is met by soft delete, per §4.
- **Sales gets no visibility into `transactions` or `transaction_items` at all.** The brief's
  Sales duties are entirely catalogue-scoped ("add new items", "remove old items"); nothing
  says Sales sees order history, so nothing is granted there. Proven: both `SELECT` and
  `UPDATE` on `transactions` are refused to `sales_svc`.
- **No permissive future-table defaults.** A newly created relation can contain an entirely new
  sensitivity class, so every role starts with no access. Its owner must make a reviewed,
  explicit grant after classifying the data.

## 6. Re-running the proof

The self-contained Docker run builds a fresh Section 2 database and the pytest image, waits until
the complete seed is queryable, runs the suite, and returns pytest's exit status:

```bash
cd section3_system_design/design1_database_access
docker compose up --build --abort-on-container-exit --exit-code-from access-tests
```

PostgreSQL uses a Compose-managed `tmpfs`, so its test data is ephemeral and every stopped/start
cycle initializes the database from empty. Use `docker compose down` afterward to remove the
stopped containers and network.

The pytest suite connects as `logistics_svc`, `analytics_svc`, and `sales_svc` in turn (dev
passwords, see `04_roles.sql`) and runs every permitted and forbidden case listed above.
Each case is independently reported by pytest, and assertion failures include the real Postgres
error text. An unexpected success (a forbidden operation that worked) fails its test as a
privilege leak. Fixtures restore mutated transactions and remove temporary rows and tables.
The test image connects directly to PostgreSQL over the Compose network; it does not mount the
host Docker socket.

For a local pytest run against a database published on port 5432:

```bash
python -m pip install -r section3_system_design/design1_database_access/requirements.txt
pytest section3_system_design/design1_database_access -q
```

`DB_HOST`, `DB_PORT`, `DB`, `ADMIN_USER`, and `ADMIN_PASSWORD` are overridable environment
variables.

The captured output of the last run against a freshly built container is in
[`VERIFICATION.md`](VERIFICATION.md): **33 cases, 33 pass, 0 fail.**
