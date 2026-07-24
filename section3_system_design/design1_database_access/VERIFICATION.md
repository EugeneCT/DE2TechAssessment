# Section 3 / Design 1 — verification output

Captured from a real, self-contained Docker Compose run of
[`tests/test_access.py`](tests/test_access.py). Compose built the Section 2 image from its
Dockerfile, initialized an empty ephemeral data directory, waited for seeded data to become queryable, and
then ran the separate pytest container. The 33 access cases are the 23 migrated one-for-one from
the original shell verifier, plus 9 added for the `item_prices` temporal-pricing design
(price-read access for each role and the two-layer write-once proof), plus 1 added when
Logistics moved from a direct `UPDATE` grant to the `complete_transaction` function
(proving it still cannot cancel a transaction). 23 + 9 + 1 = 33, all passing.

```bash
cd section3_system_design/design1_database_access
docker compose up --build --abort-on-container-exit --exit-code-from access-tests
```

The Compose healthcheck does not report healthy until seeded line-item data is queryable. This
avoids the temporary init server race that makes `pg_isready` alone insufficient. The verifier
connects over the internal Compose network and requires no Docker socket mount.

## Full output

```
................................                                         [100%]
33 passed in 0.72s
```

Exit status: `0`.

Run without `-q` to see every descriptive test ID. On failure, pytest reports the SQL role and
the real PostgreSQL error text. The suite also treats an unexpected success as a privilege leak,
and fixtures restore the transaction changed by Logistics and remove temporary items and tables.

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
