# Section 1 — Membership Application Pipeline (Design)

Date: 2026-07-23
Status: Approved
Scope: Section 1 of the GovTech Data Engineer (II) tech challenge only.

## 1. Purpose

Ingest membership-application CSVs dropped hourly into a folder, clean and validate them, mint
membership IDs for successful applications, and consolidate the results into a `successful/` and
an `unsuccessful/` folder for downstream engineers. Orchestrated by Airflow running in Docker.

## 2. Requirements traced to the brief

| Brief requirement | Where it is satisfied |
|---|---|
| Ingest datasets dropped into a folder hourly | `ingest.py` globs `data/incoming/*.csv`; DAG runs `@hourly` |
| Varying number of datasets per batch | Glob-based discovery; no hardcoded filenames or count |
| Split `name` into `first_name`, `last_name` | `transform.py` |
| Format birthday to `YYYYMMDD` | `transform.py` |
| Remove rows with no name (treat as unsuccessful) | `validate.py`, reason `missing_name` |
| New `above_18` field derived from birthday | `transform.py` |
| Mobile number is 8 digits | `validate.py`, reason `mobile_not_8_digits` |
| Over 18 as of 1 Jan 2022 | `validate.py`, reason `not_above_18` |
| Valid email | `validate.py`, reasons `email_invalid_format` / `email_domain_not_allowed` |
| Membership ID `<last_name>_<sha256(YYYYMMDD)[:5]>` | `membership.py` |
| Consolidate successes into one folder, failures into another | `pipeline.py` writes one file per batch to each folder |
| Scheduling via cron or Airflow | Dockerised Airflow |
| Markdown documentation | `section1_data_pipeline/README.md` |
| Submit processed datasets and scripts | Committed under `data/` and `src/` |

## 3. Input data facts (measured, not assumed)

4,999 rows total — 1,999 from `applications_dataset_1.csv`, 3,000 from `applications_dataset_2.csv`.
Columns: `name,email,date_of_birth,mobile_no`. Zero nulls, zero duplicate rows, zero duplicate emails.

- **`date_of_birth` has 4 formats**, disambiguated by separator and year position:
  `YYYY-MM-DD` (1,266) · `YYYY/MM/DD` (1,260) · `MM/DD/YYYY` (1,254) · `DD-MM-YYYY` (1,219).
  The separator carries the day/month convention: slash-with-year-last is month-first
  (max field1 = 12, and 760 rows have field2 > 12); dash-with-year-last is day-first
  (max field2 = 12, and 735 rows have field1 > 12). 978 rows are individually ambiguous
  (both fields ≤ 12) and are resolved by the format family, not per-row inspection.
- **`mobile_no`** digit-lengths: 5 (1,260) · 6 (1,269) · 7 (1,229) · 8 (1,241).
  **304 values contain a single space** (e.g. `6655 1251`). Non-digits must be stripped before the
  8-digit test, or those 304 valid numbers are wrongly rejected.
- **`email`** — all 4,999 are RFC-valid. TLDs: com (3,007) · net (516) · biz (502) · info (491) ·
  org (483). **Zero** end in `@emailprovider.com`/`.net`. All 3,351 distinct domains are
  generated surname domains (`smith.com`, `johnson.com`, …); **zero** are real consumer providers.
- **`name`** — 0 empty, 0 hyphens, 0 apostrophes, plain ASCII. Token counts: 2 (4,798) · 3 (181) ·
  4 (20). Honorific prefixes `Mr. Dr. Mrs. Miss Ms.` and suffixes `MD DDS DVM PhD Jr. Sr. II III`.

## 4. Key decisions

### 4.1 Email validity (the central judgment call)

The brief says a valid email "ends with `@emailprovider.com` or `@emailprovider.net`". Zero rows
match that literally, so the literal rule yields an empty successful folder. `emailprovider` is a
placeholder. The rule is split into two halves:

- **Well-formedness** — delegated to the `email-validator` library (RFC 5322 + IDNA). All 4,999
  rows pass, so it does not discriminate, but it is the correct tool and is more rigorous than a
  hand-rolled regex.
- **Domain acceptability** — a business policy no library can decide. Exposed as configuration:

  | `EMAIL_DOMAIN_POLICY` | Rule | Rows passing the email check |
  |---|---|---|
  | `literal` | ends exactly `@emailprovider.com` / `.net` | 0 |
  | **`tld`** *(default)* | TLD is `.com` or `.net`, domain name free | 3,523 |
  | `provider_allowlist` | domain in a curated real-provider set (gmail/hotmail/yahoo/…) | 0 |

  Only `tld` yields a non-empty successful folder. `provider_allowlist` is retained so the
  documentation can reproducibly demonstrate that the "real email provider" reading rejects 100%
  of applicants.

**Rejected: MX / deliverability checking.** `email-validator`'s `check_deliverability` was tested:
11 of 15 sampled domains have live MX records (`miller.com` → Google, `brown.com` → Outlook,
`smith.com` → none). These are real registered domains, so the result is arbitrary, varies with
live DNS, requires 3,351 lookups per batch, and is not reproducible by a grader. Unacceptable for
a deterministic batch pipeline.

### 4.2 Age cutoff

"Over 18 as of 1 Jan 2022" ⇒ born on or before **2003-12-31** (equivalently `dob < 2004-01-01`).
Someone born 2004-01-01 turns exactly 18 on 2022-01-01, which is not *over* 18.
**Immaterial on this data:** zero rows have `dob = 2004-01-01`, so the strict and inclusive
readings produce the identical count (3,936).

### 4.3 Name splitting

Strip known honorific prefixes and suffixes, then `first_name` = first remaining token,
`last_name` = last remaining token. **Validated, not assumed:** after stripping, every one of the
4,999 names reduces to exactly 2 tokens, and the email local-part equals `First_Last` for
4,999/4,999 rows. This matters because the membership ID is derived from `last_name`.

### 4.4 Membership IDs are not unique

`<last_name>_<sha256(YYYYMMDD)[:5]>` collides when two applicants share a surname and a birthday.
Confirmed: `Kenneth Williamson` (`10-03-1954`) and `Bethany Williamson` (`1954/03/10`) both mint
`Williamson_2b72a` — **705 distinct IDs from 706 successful applications**. The pipeline emits the
ID as specified and does not deduplicate. Consequence for Section 2: `membership_id` must not be
the sole primary key; use a surrogate key.

### 4.5 Unparseable dates are rejected, not fatal

A `date_of_birth` matching none of the 4 known patterns yields reason `dob_unparseable` and routes
the row to unsuccessful. No permissive fallback parser — a silently mis-parsed birthday produces a
wrong `above_18` and a wrong membership ID, which is worse than an explicit rejection.

## 5. Architecture

Pipeline logic lives in an importable package; Airflow only orchestrates. The transforms are unit
testable without an Airflow runtime, and the pipeline can be run standalone from the CLI.

```
section1_data_pipeline/
├── src/membership_pipeline/
│   ├── config.py         # EMAIL_DOMAIN_POLICY, paths, age cutoff — env-overridable
│   ├── ingest.py         # glob incoming/, read CSVs into one frame + source_file column
│   ├── transform.py      # name split, DOB → YYYYMMDD, above_18, mobile normalisation
│   ├── validate.py       # 4 rules → per-row rejection_reasons
│   ├── membership.py     # <last_name>_<sha256(YYYYMMDD)[:5]>
│   └── pipeline.py       # orchestration + CLI entrypoint
├── dags/membership_applications_dag.py
├── tests/
├── data/{incoming,archive,successful,unsuccessful}/
├── docker-compose.yaml
├── requirements.txt
└── README.md             # the required markdown documentation
```

## 6. Data flow

```
incoming/*.csv ─┬─► ingest ──► transform ──► validate ──► split
  (N files)     │              (all rows)     (4 rules)     │
                │                                           ├─► successful/successful_<batch>.csv    706
                │                                           └─► unsuccessful/unsuccessful_<batch>.csv 4293
                └────────────────────────────► archive/<batch>/  ◄── commit point, runs last
```

Transform runs on **every** row before validation, so rejected rows carry parsed fields and remain
diagnosable downstream.

## 7. Output contract

Both files carry the full transformed schema. Successful adds `membership_id`; unsuccessful adds
the applicant's original untransformed values plus `rejection_reasons`.

```
successful_<batch>.csv
  first_name,last_name,date_of_birth,email,mobile_no,above_18,membership_id
  Kenneth,Williamson,19540310,Kenneth_Williamson@perez.com,36169599,true,Williamson_2b72a

unsuccessful_<batch>.csv
  first_name,last_name,date_of_birth,email,mobile_no,above_18,
  raw_date_of_birth,raw_mobile_no,rejection_reasons
  Kristen,Horn,19740910,Kristen_Horn@lin.com,737931,true,1974-09-10,737931,mobile_not_8_digits
  William,Dixon,19860110,William_Dixon@woodward-fuller.biz,40601711,true,1986/01/10,40601711,email_domain_not_allowed
```

`date_of_birth` is the normalised `YYYYMMDD` string. `mobile_no` is the digit-stripped value.
Reasons accumulate — a row failing two rules reports both, semicolon-joined.

**Why the unsuccessful file carries raw columns.** The transform overwrites `date_of_birth` and
`mobile_no` in place, so a row rejected as `dob_unparseable` would otherwise show an empty
`date_of_birth` and no record of what the applicant actually submitted — the one thing a human
diagnosing the rejection needs. `raw_date_of_birth` and `raw_mobile_no` preserve it. The
successful file does not carry them: a successful row's values parsed cleanly by definition. No
row in the supplied data is affected, since all 4,999 dates parse; this matters for the future
hourly batches the pipeline is built to ingest.

## 8. Validation rules

| Rule | Reason code | Rows failing |
|---|---|---|
| `name` non-empty after trim | `missing_name` | 0 |
| DOB matches a known format | `dob_unparseable` | 0 |
| Mobile has exactly 8 digits after stripping non-digits | `mobile_not_8_digits` | 3,758 |
| DOB ≤ 2003-12-31 | `not_above_18` | 1,063 |
| RFC-valid address | `email_invalid_format` | 0 |
| Domain satisfies `EMAIL_DOMAIN_POLICY` | `email_domain_not_allowed` | 1,476 |

## 9. Batch and idempotency strategy

Each run globs the drop folder, consolidates all files found into one successful and one
unsuccessful file stamped with the batch ID, then moves consumed inputs to `archive/<batch_id>/`.

- `batch_id` derives from the Airflow logical date, so a **retry reuses the same ID and overwrites**
  rather than duplicating.
- Archiving is strictly the **last** step, and is a move, not a delete. A mid-pipeline failure
  leaves inputs in place for a clean retry; the worst case is a re-runnable duplicate, never data
  loss.
- `max_active_runs=1` prevents two runs racing the same drop folder.

### Atomic publish

Outputs are buffered fully in memory (4,999 rows ≈ 1 MB), written once, and published by rename:

```python
tmp = out_dir / f".{name}.csv.tmp"       # same directory ⇒ same filesystem
df.write_csv(tmp)                         # non-atomic, and invisible to `*.csv` globs
os.replace(tmp, out_dir / f"{name}.csv")  # atomic rename — the commit
```

`write_csv` is not atomic on its own, so buffering in memory shrinks the partial-read window but
does not close it. Three details are load-bearing: the temp file must be in the **same directory**
(`os.replace` is only atomic within one filesystem); it must be named so a downstream `*.csv` glob
cannot match it; and `os.replace` is used rather than `os.rename` because it overwrites an existing
target atomically on both POSIX and Windows, which a batch retry requires.

## 10. Orchestration

Airflow in Docker Compose (webserver, scheduler, Postgres metadata DB).
Schedule `@hourly`, `catchup=False`, `max_active_runs=1`.

```
discover_batch ──► process_batch ──► reconcile ──► archive_inputs
   (file list,      (run_batch())     (assert in ==   (move to archive/;
    batch_id)                          success+fail)   the commit point)
```

`reconcile` is a data-quality gate asserting no rows were silently lost between input and outputs.

## 11. Testing

- **Unit** — all 4 date formats including an ambiguous `03/04/2005` case; mobile-with-space;
  each honorific prefix and suffix; the 2003-12-31 / 2004-01-01 age boundary; all 3 email policy
  modes; membership ID hash against a known SHA256 value.
- **Synthetic fixtures** — an empty-name row and an unparseable-date row, because the real data
  contains zero of each and those rules would otherwise never execute in tests.
- **End-to-end** — running both real CSVs asserts **706 successful / 4,293 unsuccessful**, and the
  per-rule counts in §8.
- **Idempotency** — running the same batch twice asserts identical output row counts.
- **Round-trip** — asserts the raw `mobile_no` column is read as string and not coerced by polars.

## 12. Expected results

| Check | Passing rows |
|---|---|
| Mobile is exactly 8 digits (after stripping) | 1,241 |
| Email domain satisfies default `tld` policy | 3,523 |
| Name non-empty | 4,999 |
| Over 18 as of 2022-01-01 | 3,936 |
| **All four → successful** | **706** (14.1%) |
| **Any failure → unsuccessful** | **4,293** |

Under the `literal` email policy the successful count is 0, which is why that reading is not the
default.

## 13. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Email interpretation may not match the grader's intent | All three policies runnable via config; counts (706 / 0 / 0) tabulated in the README so the judgment is visible and reversible in one line |
| Date-format inference is dataset-wide; a future vendor file could use a different convention and parse silently wrong | Strict matching against the 4 known patterns only; anything else is rejected as `dob_unparseable` rather than guessed |
| Downstream reads a partially written output file | Atomic temp-write + `os.replace`; temp name excluded from `*.csv` globs (§9) |
| Inputs left in place would be reprocessed every hour, duplicating rows | Archive-on-success as the final task; deterministic `batch_id` means retries overwrite; idempotency covered by test |
| polars may infer `mobile_no` as an integer, corrupting the 304 space-containing values | Force all columns to `String` at read time; assert round-trip in a test |

## 14. Out of scope

Loading successful applications into PostgreSQL is Section 2. This spec covers file output only.
