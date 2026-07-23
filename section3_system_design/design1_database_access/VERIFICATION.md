# Section 3 / Design 1 — verification output

Captured from a real run of [`verify_access.sh`](verify_access.sh) against a **freshly built**
container — `docker compose down -v` (drops the named volume, so the entrypoint's
`docker-entrypoint-initdb.d` scripts, including `04_roles.sql`, genuinely re-run from empty)
followed by `docker compose up -d --build`, waited for the *second*
`database system is ready to accept connections` log line (see `section2_database/README.md` —
`pg_isready` alone reports ready before the seed has finished).

```
Docker version 28.3.3, build 980b856
Docker Compose version v2.39.2-desktop.1
```

```bash
cd section2_database
docker compose down -v
docker compose up -d --build
# wait for the second "database system is ready to accept connections" log line
cd ..
./section3_system_design/design1_database_access/verify_access.sh
```

Init log confirmed clean — no `ERROR`/`FATAL` lines anywhere in `docker logs` for the container,
including while `04_roles.sql` ran (visible directly: `CREATE ROLE` ×3, `REVOKE` ×2, `GRANT` ×9,
`CREATE VIEW`, `COMMENT`, `ALTER DEFAULT PRIVILEGES`, `COMMIT`, all with no error in between).

## Full output

```
Section 3 / Design 1 -- access strategy verification
Container: section2_database-db-1   Database: sales   2026-07-23T09:42:37Z

----------------------------------------------------------------------
== Logistics -- permitted ==
----------------------------------------------------------------------
[PASS] Logistics SELECTs total weight from v_transaction_totals
[PASS] Logistics updates a transaction's status and completed_at

----------------------------------------------------------------------
== Logistics -- forbidden ==
----------------------------------------------------------------------
[PASS] Logistics updates transactions.member_id (column not granted) -- correctly denied
         ERROR:  permission denied for table transactions
[PASS] Logistics inserts into transactions -- correctly denied
         ERROR:  permission denied for table transactions
[PASS] Logistics deletes from transactions -- correctly denied
         ERROR:  permission denied for table transactions
[PASS] Logistics creates a table in public -- correctly denied
         ERROR:  permission denied for schema public

----------------------------------------------------------------------
== Analytics -- permitted ==
----------------------------------------------------------------------
[PASS] Analytics SELECTs from the membership-status view (v_member_profile)
[PASS] Analytics SELECTs from sales data (transactions)

----------------------------------------------------------------------
== Analytics -- forbidden ==
----------------------------------------------------------------------
[PASS] Analytics UPDATEs a transaction (should not update any table) -- correctly denied
         ERROR:  permission denied for table transactions
[PASS] Analytics INSERTs into transactions (read-only, no writes) -- correctly denied
         ERROR:  permission denied for table transactions
[PASS] Analytics DELETEs from transactions (read-only, no writes) -- correctly denied
         ERROR:  permission denied for table transactions
[PASS] Analytics UPDATEs the membership-status view -- correctly denied
         ERROR:  permission denied for view v_member_profile
[PASS] Analytics SELECTs directly from members (PII) -- correctly denied
         ERROR:  permission denied for table members
[PASS] Analytics creates a table in public -- correctly denied
         ERROR:  permission denied for schema public

----------------------------------------------------------------------
== Sales -- permitted ==
----------------------------------------------------------------------
[PASS] Sales inserts a new item
[PASS] Sales retires the item it just inserted (is_active = false)

----------------------------------------------------------------------
== Sales -- forbidden ==
----------------------------------------------------------------------
[PASS] Sales DELETEs an item that has line items (item_id 50, 10 such items in the seed) -- correctly denied
         ERROR:  permission denied for table items
[PASS] Sales reads transactions -- correctly denied
         ERROR:  permission denied for table transactions
[PASS] Sales writes transactions -- correctly denied
         ERROR:  permission denied for table transactions
[PASS] Sales creates a table in public -- correctly denied
         ERROR:  permission denied for schema public

----------------------------------------------------------------------
== Default privileges on future tables ==
----------------------------------------------------------------------
[PASS] Logistics reads a table created after the grants, with no extra GRANT
[PASS] Analytics reads a table created after the grants, with no extra GRANT
[PASS] Sales does NOT get default SELECT on future tables (out of scope for Sales) -- correctly denied
         ERROR:  permission denied for table zz_verify_future_table

----------------------------------------------------------------------
== Summary ==
----------------------------------------------------------------------
PASS: 23   FAIL: 0
All cases behaved as designed.
```

`echo $?` immediately after the run: `0`.

Two cases were added after the first capture of this output: Analytics `INSERT` and `DELETE`
against `transactions`, both denied. The brief says Analytics "should not be able to perform
updates on any tables"; the original script proved `UPDATE` denied but left `INSERT`/`DELETE`
unproved by the script (the underlying grants had already been checked manually and confirmed
absent). 21 cases became 23.

## Reading the two non-obvious lines

**`Analytics UPDATEs the membership-status view -- ERROR: permission denied for view
v_member_profile`.** `v_member_profile` is a plain single-table view with no `INSTEAD OF`
triggers, so Postgres's automatically-updatable-view machinery would normally translate an
`UPDATE` on it into an `UPDATE` on `members`. That machinery is never reached here: the
privilege check on the view itself (Analytics holds `SELECT` only, no `UPDATE`) fires first,
so the error names the view, not the underlying table.

**`Sales DELETEs an item that has line items -- ERROR: permission denied for table items`, not
a foreign-key error.** `assumptions.md` (S3.4) reasons about the FK from `transaction_items`
as *why* granting `DELETE` would be a bad idea. The implemented grant is stronger than that
reasoning alone would require: `DELETE` is never granted at all, so the privilege check denies
the statement before Postgres ever reaches the referential-integrity check. The FK is a second,
independent line of defence (see `section2_database/README.md` §4 for the FK violation proof
against `sales_admin`, who *does* have `DELETE`) — this run demonstrates the first one, which
is the one `sales_svc` actually hits.

## What was NOT found

No case behaved unexpectedly. In particular, no forbidden operation succeeded — there is no
privilege leak to report from this run.
