# Section 1: Membership Application Pipeline

Hourly pipeline that ingests membership-application CSVs, cleans and validates them,
mints membership IDs for successful applications, and splits the output into
successful/unsuccessful folders for downstream engineers.

## 1. Overview

An e-commerce company batches membership applications into a varying number of CSV
files and drops them into an "incoming" folder once an hour. This pipeline:

1. Discovers every `*.csv` currently in the drop folder.
2. Cleans and derives fields (name split, birthday normalisation, mobile digits).
3. Applies four validity rules to decide success or failure, recording every failed
   rule per row.
4. Mints a membership ID for each successful row.
5. Publishes two consolidated CSVs — one per outcome — and archives the consumed
   inputs under the batch id.

It runs two ways: as a one-shot CLI command for local/manual batches, and as an
Airflow DAG scheduled `@hourly` (Section 8). Both call the same
`membership_pipeline.pipeline.run_batch` function, so the processing logic is
identical regardless of how a run is triggered.

## 2. Quick start

### Local (CLI)

```bash
cd section1_data_pipeline
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp ../applications_dataset_1.csv ../applications_dataset_2.csv data/incoming/
python -m membership_pipeline
```

The two root-level CSVs are the immutable raw inputs for this whole take-home —
**copy them into `data/incoming/`, never move them.** (`run_batch` archives
whatever it finds in `data/incoming/` after a run, so if the root copies were
moved instead of copied there would be nothing left at the repo root.) Skip
this step and `python -m membership_pipeline` still runs, but against an empty
drop folder — the pipeline is not broken, there is simply nothing to process
yet.

A successful run against both datasets prints one line to stdout:

```
batch=<current-UTC-hour> in=4999 successful=706 unsuccessful=4293 skipped=0
```

(`batch` is the current UTC hour by default, e.g. `20260723T1000` — see
`--batch-id` below.) It also writes `data/successful/successful_<batch-id>.csv`
and `data/unsuccessful/unsuccessful_<batch-id>.csv`, and moves the two input
files into `data/archive/<batch-id>/`.

**The editable install (`pip install -e .`) is required, not optional.**
`pyproject.toml` sets `pythonpath = ["src"]` under `[tool.pytest.ini_options]` —
that entry only applies to `pytest`. It does not put `src/` on `sys.path` for a
plain `python` invocation, so without the install `python -m membership_pipeline`
— the command a grader runs first — fails with `ModuleNotFoundError: No module
named 'membership_pipeline'`.

`pyproject.toml` is the only place dependencies are pinned. `pip install -e .`
gives the three runtime pins (`polars==1.43.0`, `email-validator==2.3.0`,
`nameparser==1.4.0`); `pip install -e ".[dev]"` adds the test and lint tooling
(`pytest`, `ruff`, `mypy`). There is deliberately no `requirements.txt`: a second
file pinning the same packages could drift from this one, and the Docker test
image would then verify different versions than a developer runs locally.

`python -m membership_pipeline` processes whatever is in `data/incoming/`, prints
a one-line summary (`batch=... in=... successful=... unsuccessful=... skipped=...`),
and archives the consumed files under `data/archive/<batch-id>/`. Pass `--batch-id`
to set the id explicitly (it defaults to the current UTC hour), `--no-archive`
to leave inputs in place for a repeated local run, and `--ignore-ledger` to
bypass the already-processed check (Section 8) for operational recovery.

### Docker (Airflow)

```bash
cd section1_data_pipeline
cp .env.example .env
sed -i "s/^AIRFLOW_UID=.*/AIRFLOW_UID=$(id -u)/" .env
docker compose up -d
```

Create `.env` first from the committed example. It lists all three local settings:
`AIRFLOW_UID`, `AIRFLOW_ADMIN_USERNAME`, and `AIRFLOW_ADMIN_PASSWORD`. The example
login is `admin` / `admin`; change both credential values in `.env` before starting
the stack if desired. These are development-only credentials.

Every Airflow service in `docker-compose.yaml` runs as
`${AIRFLOW_UID:-50000}:0`, and the bind-mounted `./logs` and `./data` directories
are owned by the host user, not uid 50000. `.env.example` documents the variables;
`.env` itself is git-ignored because the UID is host-specific (`id -u`
differs per machine) and local credentials must not be committed. Skipping this
step no longer breaks the stack —
`airflow-init` runs as root and `chown -R`s both directories before anything
else touches them — but without `.env` it chowns to the default uid 50000, and
files Airflow subsequently writes into the bind mounts end up owned by uid 50000
on the host. Removing them later may need `sudo`.

**Wait for the services to actually be ready before checking the DAG.**
`docker-compose.yaml` sets `_PIP_ADDITIONAL_REQUIREMENTS: polars==1.43.0
email-validator==2.3.0 nameparser==1.4.0`, which the base Airflow image installs at container
*startup*, not at image build time — the DAG imports `membership_pipeline`,
which imports `polars`, so the DAG cannot load until that install finishes. A
check run seconds after `docker compose up` can therefore report a transient
`ModuleNotFoundError: polars` while that install is still in flight.
Only the `postgres` service defines a healthcheck, so `docker compose ps` will
show the Airflow services as `Up` and never `(healthy)` — that is expected, do
not wait for a health state that will never appear. The real readiness signal:

```bash
docker compose exec airflow-scheduler airflow dags list-import-errors
```

Wait until this reports no import errors, then open `http://localhost:8080`
and log in with the `AIRFLOW_ADMIN_USERNAME` and `AIRFLOW_ADMIN_PASSWORD` values
listed in `.env`. The `membership_applications` DAG runs hourly; trigger it manually
from the UI to process whatever is in `data/incoming/` immediately.

## 3. Repository layout

```
section1_data_pipeline/
├── src/membership_pipeline/
│   ├── __main__.py     # CLI entrypoint: python -m membership_pipeline
│   ├── config.py        # Config dataclass, age cutoff/email policy constants, env loading
│   ├── ingest.py         # Drop-folder discovery and typed CSV reading
│   ├── transform.py      # Name split, DOB parsing/formatting, mobile normalisation, above_18
│   ├── validate.py       # Email well-formedness, domain policy, per-rule rejection reasons
│   ├── membership.py     # Membership ID minting (last_name + SHA256(YYYYMMDD)[:5])
│   ├── ledger.py          # Content checksum + JSONL already-processed ledger (file_checksum/load_ledger/append_ledger)
│   └── pipeline.py       # run_batch: orchestrates ingest -> transform -> validate -> publish -> archive
├── dags/
│   └── membership_applications_dag.py   # Airflow TaskFlow DAG: discover/process/reconcile/archive
├── tests/                # pytest suite; conftest.py seeds isolated tmp_path data roots
├── data/
│   ├── incoming/         # drop folder (empty except .gitkeep in the repo)
│   ├── successful/       # published successful_<batch-id>.csv files
│   ├── unsuccessful/      # published unsuccessful_<batch-id>.csv files
│   ├── archive/<batch-id>/   # consumed input files, moved here after a successful run, hashed by content
│   ├── duplicates/<batch-id>/   # files skipped as already-processed, same hashed-name scheme
│   └── .processed_ledger.jsonl   # append-only JSONL record of every processed file's checksum
├── docker-compose.yaml   # postgres + airflow-init/webserver/scheduler for the DAG
├── Dockerfile.test       # pytest image; PYTHON_VERSION build arg drives the CI matrix
├── Dockerfile.test.dockerignore  # limits its root build context to tests, source, and input CSVs
├── Dockerfile.dagcheck   # Airflow image for the DAG structure tests
├── Dockerfile.dagcheck.dockerignore
├── .env.example          # local UID and Airflow web-login variables; copy to .env
└── pyproject.toml        # package metadata, pinned deps, pytest/ruff/mypy config
```

Every processing function lives in `src/membership_pipeline`, decoupled from
Airflow, so the whole pipeline is unit-testable without an Airflow runtime and
the DAG (`dags/membership_applications_dag.py`) is a thin orchestration layer
that only sequences calls into it.

## 4. Success criteria

The brief specifies four rules for success: a non-empty name, an 8-digit
mobile number, being over 18, and a valid email. This implementation evaluates
those four rules as the **six** reason codes below, recorded in
`rejection_reasons` when a rule fails (order below is the order the codes are
evaluated and appear in the output):

| # | Rule | Reason code when it fails |
|---|------|---------------------------|
| 1 | `name` is non-empty after stripping whitespace | `missing_name` |
| 2 | `date_of_birth` parses under one of the four recognised formats | `dob_unparseable` |
| 3 | `mobile_no`, with all non-digit characters removed, is exactly 8 digits | `mobile_not_8_digits` |
| 4 | Applicant was over 18 as of 1 Jan 2022 (born on or before 2003-12-31) | `not_above_18` |
| 5 | `email` is RFC-5322/IDNA well-formed | `email_invalid_format` |
| 6 | The email's domain satisfies the configured domain policy (default: ends in `.com` or `.net`) | `email_domain_not_allowed` |

Two of these six do not map one-for-one onto the brief's four. Rows 5 and 6
are the brief's single email rule, split into two independently checkable
conditions (RFC well-formedness and domain policy — see Section 5.1). Row 2,
`dob_unparseable`, is not one of the brief's four rules at all — it is an
implicit prerequisite for evaluating rule 4: a `date_of_birth` that does not
parse under any recognised format cannot be shown to be over 18, so an
unparseable birthday fails `dob_unparseable` and `not_above_18` together (see
Section 5.3). A row can fail more than one rule; every failed code is
recorded, joined with `;`, so downstream engineers see the full picture rather
than only the first failure.

## 5. Assumptions and judgment calls

### 5.1 The email rule (the central judgment call)

The brief uses `emailprovider` as a generic provider label. The supplied data
contains 3,351 distinct, generated surname domains and none belongs to a
consumer webmail provider. A provider-only allowlist would therefore reject
every application, which cannot support the downstream successful-applications
flow requested by the task.

The pipeline treats `emailprovider` as a placeholder for "the applicant's email
provider" and validates in two independent stages:

1. **RFC well-formedness** (`is_rfc_valid_email` in `validate.py`), delegated to
   the `email-validator` library rather than a hand-rolled regex. This checks
   syntax and IDNA-encodability, not whether the domain actually exists or
   accepts mail.
2. **A domain-acceptability policy** (`domain_allowed_expr`), which is
   configurable via the `EMAIL_DOMAIN_POLICY` environment variable. Exactly two
   values are supported:

| Policy | Rule | Successful applications |
|---|---|---|
| `provider_allowlist` | Domain is in a fixed list of consumer providers (gmail.com, outlook.com, icloud.com, ...) | 0 |
| **`tld` (default)** | Domain ends in `.com` or `.net` | **706** |

Reproduce these by running (from `section1_data_pipeline/`, with both raw
datasets copied into `data/incoming/`):

```bash
EMAIL_DOMAIN_POLICY=provider_allowlist ./.venv/bin/python -m membership_pipeline --batch-id policy_provider_allowlist --no-archive --ignore-ledger
./.venv/bin/python -m membership_pipeline --batch-id policy_tld --no-archive --ignore-ledger   # tld is the default
```

`--ignore-ledger` is required here because each command reprocesses the same
files under a *different* batch id -- without it, the already-processed
ledger (Section 8) would treat run 2 as a duplicate drop of run 1's files and
skip it, publishing nothing.

`tld` is the default because it is the only policy that accepts anyone in the
supplied data and it keeps the two TLDs named in the brief as the acceptance
criterion for the applicant's domain.

`load_config()` honours a second environment variable alongside
`EMAIL_DOMAIN_POLICY`: **`PIPELINE_DATA_ROOT`**, which overrides where the
pipeline looks for `incoming/`, `successful/`, `unsuccessful/`, and
`archive/` (defaults to the package-relative `data/` directory shown in
Section 3). `docker-compose.yaml` sets it to `/opt/airflow/data` so the
Airflow containers read and write the same bind-mounted `./data` this repo's
CLI uses locally; it is not normally needed for local CLI runs, which use the
default.

**MX/deliverability checking was deliberately rejected.** `email-validator`
supports `check_deliverability=True`, which performs a live DNS MX lookup per
address. That was ruled out because it makes the pipeline's output depend on
network state and DNS at run time — the same input file could produce a
different split on different days, or in an environment without outbound DNS
(e.g. a sandboxed CI run), which is incompatible with an hourly batch pipeline
that is expected to be deterministic and re-runnable. `check_deliverability`
is explicitly passed as `False` in `validate.py`.

### 5.2 The 18-and-over cutoff

"Over 18 as of 1 Jan 2022" is read strictly: someone born 2004-01-01 turns
exactly 18 on that date, which is 18, not *over* 18. The last qualifying birth
date is therefore **2003-12-31** (`AGE_CUTOFF_DOB` in `config.py`). This
distinction only matters if a row falls exactly on the 2004-01-01 boundary —
checked directly against the data: **no row in either dataset has that
birthday**, so the strict and inclusive ("18 or over") readings of the brief
produce an identical split either way. This is stated rather than left implicit
because it is exactly the kind of one-day edge case that silently changes an
output count if left unverified.

### 5.3 Four date formats, disambiguated by separator

`date_of_birth` arrives in four formats with no format indicator column:

| Format | Example | Separator | Year position |
|---|---|---|---|
| `YYYY-MM-DD` | `1975-08-27` | dash | first |
| `YYYY/MM/DD` | `1975/08/27` | slash | first |
| `MM/DD/YYYY` | `08/27/1975` | slash | last |
| `DD-MM-YYYY` | `27-08-1975` | dash | last |

All 4,999 rows match exactly one of the four patterns (verified — zero
unparseable). The two year-first formats are unambiguous. The two year-last
formats would be ambiguous on their own — `05/03/1990` could be 5 March or 3
May — except that the **separator carries the day/month convention**: slash
means month-first (US convention), dash means day-first. This isn't an
arbitrary tie-break; it was verified against the data before being encoded as a
rule: **978 rows** have both leading fields ≤ 12 (i.e. genuinely ambiguous by
value alone — either reading would produce a valid date) and are resolved only
by the separator rule, not by falling outside a valid day or month range.
`parse_dob_expr` in `transform.py` matches each pattern strictly by regex before
parsing, so a value that doesn't match any of the four shapes becomes `null`
rather than being guessed at by a lenient parser.

### 5.4 Name parsing is delegated to `nameparser`

Names carry honorific prefixes (`Mr.`, `Mrs.`, `Ms.`, `Miss`, `Dr.`, `Prof.`,
`Rev.`) and suffixes (`MD`, `DDS`, `DVM`, `PhD`, `Jr.`, `Sr.`, `II`, `III`,
`IV`) that are not part of the applicant's name and would otherwise corrupt the
`first_name`/`last_name` split (and, since `last_name` feeds the membership ID
hash, the minted ID). Rather than a hand-rolled regex, `first_name_expr` /
`last_name_expr` / `core_name_expr` in `transform.py` parse each name once
via `nameparser.HumanName`, which strips honorifics and additionally
understands nobiliary particles (`Ludwig van Beethoven` → last name
`van Beethoven`) and "Last, First" comma ordering — cases a fixed honorific
list never handled. A single-token name (e.g. `Cher`) has no surname for
`nameparser` to find, so `last_name` falls back to `first_name` rather than
minting a malformed `_<hash>` membership ID with no surname.

This was benchmarked, not assumed correct: `nameparser` was run against all
4,999 real names and its `first`/`last` split agrees with the previous
hand-rolled-regex implementation on **4,999 of 4,999** rows. Independently,
after parsing, **all 4,999 names reduce to exactly two core tokens**, and each
core name matches the local part of that applicant's own email address (e.g.
`Patty Smith` / `Patty_Smith@ross.com`) for all 4,999 rows. Both checks would
fail if parsing were incomplete (a name would retain 3+ tokens) or too
aggressive (a stripped token would no longer match the email local part), so
together they give confidence the switch to `nameparser` is behaviour-preserving
on this dataset rather than only looking plausible.

### 5.5 Membership IDs are not unique

The brief specifies `<last_name>_<sha256(YYYYMMDD)[:5]>` with no further
disambiguation. Two applicants sharing both a surname and a birthday
necessarily mint the same ID. This isn't hypothetical: **Kenneth Williamson**
and **Bethany Williamson** are both born on the same day and both mint
`Williamson_2b72a` — the 706 successful applications produce only **705
distinct membership IDs**. The pipeline mints IDs exactly as specified (it does
not invent a disambiguator the brief doesn't ask for), but this means
`membership_id` **cannot** be used as a primary key downstream. This was a hard
constraint on the Section 2 (Databases) schema, built at
[`section2_database/`](../section2_database/): the `members` table there uses a
surrogate primary key (an auto-incrementing `member_id`) and stores
`membership_id` as a plain, non-unique, indexed attribute, not the key itself
(confirmed there — 706 members, 705 distinct `membership_id` values).

### 5.6 The data is small: single-node, in-memory processing

The brief fixes the cadence (hourly) and the shape (a varying number of CSVs per
drop) but says nothing about volume, intensity, or velocity. The design reads the
data as small and processes each batch on a single node, entirely in memory: one
polars process reads the whole batch into a DataFrame, transforms it, and writes
it out. There is no distributed engine (Spark, Dask, Beam), no partitioning, and
no streaming.

This is measured, not assumed. The two supplied datasets are **296 KB for 4,999
rows — about 61 bytes per row** — so the in-memory working set is a few MB even
with every derived column. Hourly human sign-ups for a single company do not
produce batches a single machine cannot hold; at this row size a batch would need
roughly **17.7 million rows (about 3,500× the supplied volume)** to reach a 1 GB
in-memory footprint before RAM is even a question.

Not using a distributed engine is therefore a deliberate choice, not an oversight,
and the escalation path is recorded rather than built: if a batch outgrew one
machine's RAM, polars' streaming engine (which spills to disk) is the first step;
if it outgrew one node's hourly wall-clock budget, partitioning the drop folder
across Airflow mapped tasks is the second; a distributed engine is warranted only
when a single batch exceeds one machine. Each rung is deferred until the data
warrants it. See **A13** in [`../assumptions.md`](../assumptions.md) for the full
reasoning, including why duckdb was also weighed and set aside.

## 6. Output contract

### Successful (`data/successful/successful_<batch-id>.csv`)

Columns: `first_name, last_name, date_of_birth, email, mobile_no, above_18, membership_id`

```
first_name,last_name,date_of_birth,email,mobile_no,above_18,membership_id
Patty,Smith,19750827,Patty_Smith@ross.com,59428759,true,Smith_c7677
```

### Unsuccessful (`data/unsuccessful/unsuccessful_<batch-id>.csv`)

Columns: `first_name, last_name, date_of_birth, email, mobile_no, above_18, raw_date_of_birth, raw_mobile_no, rejection_reasons`

```
first_name,last_name,date_of_birth,email,mobile_no,above_18,raw_date_of_birth,raw_mobile_no,rejection_reasons
William,Dixon,19860110,William_Dixon@woodward-fuller.biz,40601711,true,1986/01/10,40601711,email_domain_not_allowed
```

`date_of_birth` and `mobile_no` hold the cleaned/normalised values on both
outputs (`YYYYMMDD`, digits-only) so downstream consumers of either file get
consistent formats. The unsuccessful file additionally carries
`raw_date_of_birth` and `raw_mobile_no` — the applicant's original,
untransformed values — because a row rejected for `dob_unparseable` would
otherwise show an empty `date_of_birth` with no trace of what was actually
submitted, which is exactly what a human diagnosing the rejection needs.
Successful rows never need this (their cleaned values are, by definition,
valid), so the successful schema omits both raw columns. `rejection_reasons` is
a `;`-joined list of every failed rule in `REASON_CODES` order (Section 4); an
empty value never appears there because such rows are in the successful file
instead.

## 7. Results

Processing both supplied datasets (`applications_dataset_1.csv`,
`applications_dataset_2.csv`; 1,999 + 3,000 = 4,999 rows) under the default
`tld` email policy:

```
batch=20260723T1000 in=4999 successful=706 unsuccessful=4293
```

Per-rule failure counts (a row can fail more than one rule, so these do not sum
to 4,293):

| Reason code | Count |
|---|---|
| `missing_name` | 0 |
| `dob_unparseable` | 0 |
| `mobile_not_8_digits` | 3,758 |
| `not_above_18` | 1,063 |
| `email_invalid_format` | 0 |
| `email_domain_not_allowed` | 1,476 |

No row is missing a name and every date parses (Section 5.3), so those two
rules never fire on this data; they remain in the code because the brief
requires them and a future batch could contain rows that trip them. Every
email in the data is a syntactically valid address (no `email_invalid_format`
failures) — the entire email-driven rejection count comes from the domain
policy, which is the point of Section 5.1.

## 8. Scheduling

`dags/membership_applications_dag.py` defines an Airflow TaskFlow DAG scheduled
`@hourly` (`catchup=False`, `max_active_runs=1` — a second concurrent run would
race the first over the same drop folder). It has four tasks, run in sequence:

```
discover -> process -> reconcile -> archive
```

- **`discover`** snapshots the drop folder once (`discover_input_files`) and
  derives the batch id from the DAG run's logical date
  (`data_interval_start.strftime("%Y%m%dT%H%M")`), not wall-clock time. This
  makes a retry of the same scheduled run reuse the same batch id and
  **overwrite** its previous outputs (`atomic_write_csv` replaces the file at
  that path) rather than mint a duplicate batch — the pipeline is idempotent
  per logical hour.
- **`process`** runs `run_batch` against exactly the file list `discover`
  captured — not a fresh glob — and publishes both output CSVs. Reusing the
  discovered list (rather than re-globbing) matters: a file landing in
  `incoming/` between `discover` and `process` would otherwise be picked up
  here but archived by nobody, or archived by a stale second reference; passing
  the list explicitly means it is either fully in this batch or entirely left
  for the next one. Before ingest, each file's SHA-256 checksum is checked
  against `data/.processed_ledger.jsonl`, an append-only, content-addressed
  record of every file previously processed: a checksum already recorded under
  a *different* batch id is a duplicate drop and contributes no rows, so a file
  re-dropped by mistake never publishes its members a second time. A checksum
  recorded under the *same* batch id is a retry and is processed normally, so
  overwriting a batch's own outputs still works.
- **`reconcile`** fails the run if `successful_rows + unsuccessful_rows !=
  input_rows` — a cheap sanity check that no row was silently dropped between
  ingest and publish. Files `process` skipped as duplicates are excluded from
  this count, since they were never ingested.
- **`archive`** moves the consumed input files into `data/archive/<batch-id>/`,
  renamed to `<stem>.<checksum[:8]><suffix>` so identical content re-archived
  under the same batch id (a retry) overwrites in place, while different
  content under a reused filename survives as a second, distinct file instead
  of silently replacing the first. Files `process` flagged as duplicates are
  routed the same way into `data/duplicates/<batch-id>/` instead, so the drop
  folder never accumulates them and an operator can see what was rejected and
  why. **Archiving is deliberately the last task, not part of `process`.** If
  `process` or `reconcile` fails partway, the input files are still sitting in
  `incoming/` untouched, so the batch can simply be retried (or the whole DAG
  run retried by Airflow) without any manual recovery step — the "commit point"
  for a batch is reaching `archive`, not writing the output files.

Outside Airflow, `python -m membership_pipeline` runs the same `run_batch`
function once against whatever is currently in `data/incoming/`, archiving by
default (or not, with `--no-archive`, useful for repeated local testing against
the same input files). A `cron` entry running that command hourly is an
equally valid way to satisfy the brief's scheduling requirement; the DAG is the
version actually deployed here because it gives retries, task-level logs, and
the `reconcile` gate for free.

**A zero-byte `.csv` in the drop folder aborts the whole batch.** `read_applications`
delegates to `pl.read_csv`, which raises `polars.exceptions.NoDataError` on a
completely empty file; `run_batch` does not catch it, so the batch fails before
any output is written. This is consistent with the rest of this section: the
input files are untouched (this happens before `archive`, and `process` in the
DAG hasn't reached the archive step either), so no data is lost and the batch
can be retried once the empty file is fixed or removed — but an operator
should expect a loud failure, not a silent skip of that one file.

## 9. Testing

`pyproject.toml`'s `dependencies` list only `polars`, `email-validator`, and
`nameparser` — the packages the pipeline itself imports. The test and lint
tooling lives in the `dev` extra:

```bash
cd section1_data_pipeline
pip install -e ".[dev]"
pytest tests/ -q
```

171 passing and 1 skipped. The skip is `tests/test_dag.py`, which needs Airflow:
it is a dependency of the orchestration layer rather than of the package, so the
DAG tests skip here and run in their own CI job against
`apache/airflow:2.10.5` — the same image the local stack uses.

Lint and type checks run from the same config:

```bash
ruff check .
mypy          # the package under full `strict`; see pyproject for the
              # documented per-module relaxations for tests and the DAG
```

Both also run as pre-commit hooks. They are configured in
[`.pre-commit-config.yaml`](../.pre-commit-config.yaml) at the repository root as
`repo: local` hooks, so they invoke the versions pinned in the `dev` extra above
rather than pinning ruff and mypy a second time — the hook cannot disagree with CI
about which version to run. Enable them once per clone:

```bash
pre-commit install
```

The hooks are fast (ruff ~0.01s, mypy ~0.6s) and can be skipped with
`git commit --no-verify`, which is why they are convenience rather than guarantee:
the same checks run again in CI, where they cannot be bypassed.

Every test that touches data works against an isolated
`tmp_path` data root (see `tests/conftest.py`'s `data_root`/`config`/
`real_datasets` fixtures) — no test reads or writes the real `data/` directory,
so running the suite never disturbs the committed processed datasets.

For a submission-ready run with no local Python dependency, build from the repository root.
The root context is required because the end-to-end fixtures copy the two original input CSVs:

```bash
docker build -f section1_data_pipeline/Dockerfile.test -t section1-tests .
docker run --rm section1-tests
```

This image runs the same tests as the local command; it is a reproducible wrapper, not a second
test implementation. GitHub Actions runs this exact image on every push and pull request.

The end-to-end tests in `tests/test_pipeline.py` run the real pipeline against
copies of both real, unmodified source CSVs (not synthetic fixtures) and assert
the exact figures in Section 7: 4,999 rows in, 706 successful, 4,293
unsuccessful, the same per-rule failure counts, that every row is accounted for
(`successful + unsuccessful == input`), that the `Williamson_2b72a` ID
collision from Section 5.5 actually appears twice in the output, that a run
archives its inputs and a re-run against the re-supplied archive is idempotent
(same counts, output file overwritten rather than duplicated), and that the
`provider_allowlist` policy yields zero successful applications — the claim
in Section 5.1 checked directly rather than only narrated. Other test modules
cover each pipeline stage in isolation: ingestion
(schema enforcement, mobile-number-as-string handling), transform (all four
date formats, honorific stripping, mobile digit normalisation), validate (RFC
well-formedness, each domain policy, reason-code accumulation and ordering),
membership ID minting, and config (policy validation, env-var overrides).
