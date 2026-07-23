# CLAUDE.md — GovTech Data Engineer (II) Tech Challenge

Project context for this take-home. Source of truth for requirements is `README.md`;
this file captures the requirements plus data-profiling facts discovered from the raw CSVs
so we don't re-derive them each session.

## Repo layout
```
README.md                    # The challenge brief (3 sections)
assumptions.md               # REGISTER OF EVERY JUDGMENT CALL — keep current, see Conventions
applications_dataset_1.csv   # 1,999 membership applications (raw, immutable)
applications_dataset_2.csv   # 3,000 membership applications (raw, immutable)
section1_data_pipeline/      # Deliverable 1 — pipeline, Airflow DAG, tests, processed output
docs/                        # design spec and implementation plan
CLAUDE.md                    # this file
```
Columns in the raw CSVs: `name,email,date_of_birth,mobile_no`

## The challenge — 3 sections

### Section 1: Data Pipelines
Hourly pipeline that ingests membership-application CSVs dropped into a folder, cleans them,
runs validity checks, mints membership IDs for successes, and splits output into
successful / unsuccessful folders for downstream engineers. Scheduling via cron or Airflow.
Deliverables: processed datasets + scripts + a markdown doc.

**An application is SUCCESSFUL only if all hold:**
- Mobile number is exactly 8 digits
- Applicant is **over 18** as of **1 Jan 2022**
- Email is valid — ends with `@emailprovider.com` or `@emailprovider.net` (see assumption below)
- Has a non-empty `name` (rows with no name → unsuccessful)

**Required transformations:**
- Split `name` → `first_name`, `last_name`
- Normalize `date_of_birth` → `YYYYMMDD`
- Drop rows with no name (unsuccessful)
- Add boolean `above_18` derived from birthday (over 18 as of 1 Jan 2022)
- Membership ID for successes: `<last_name>_<hash>` where `hash` = SHA256 of the
  `YYYYMMDD` birthday, truncated to the **first 5 characters** of the hex digest

Consolidate across all datasets: successes → one folder, failures → another.

### Section 2: Databases
- Reuse Section 1's success/fail logic (engineers "already wrote" it → our Section 1).
- Stand up a **PostgreSQL** database via the official Docker image. Deliver a
  Dockerfile + DDL that creates the tables. Provide an **ER diagram**.
- Sales schema. Items have: Item Name, Manufacturer Name, Cost, Weight (kg).
  Transactions have: Membership ID, Items bought, Total items price, Total items weight.
  Design for a wide range of business queries (normalize; don't just store the two given queries).
- Write SQL for: (1) top 10 members by spending; (2) top 3 most frequently bought items.

### Section 3: System Design
- **Design 1 (RBAC on the Section 2 DB):** access strategy per team —
  Logistics (read sales/weight + update completed transactions),
  Analytics (read-only analysis, no writes),
  Sales (insert new items, delete old items). Least-privilege roles/grants.
- **Design 2 (Cloud image-processing platform):** architecture diagram (draw.io/Visio/PPT)
  for: API image upload + a managed Kafka stream uploading images; hosted processing code;
  images+metadata archived **7 days then auto-purged**; a BI resource for analysts.
  Must address: access control as company scales, encryption at rest + in transit,
  scale-to-demand at low cost, maintainability. Honor cloud best practices
  (manageability, scalability, security, HA, elasticity, fault-tolerance/DR, efficiency,
  low latency, least privilege). State assumptions; explain the diagram in detail.

## Submission guidelines (from brief)
- Private GitHub repo; grant access to provided users; email the link.
- **Do:** frequent commits, descriptive messages, clear docs, code comments.
- **Don't:** single mega-commit, zip submission, sparse docs, unreadable code.

## Data profile (measured from the raw CSVs — re-verified 2026-07-23)
- **Row counts:** dataset_1 = 1,999 data rows; dataset_2 = 3,000 data rows; **4,999 total**.
  Both files share the header `name,email,date_of_birth,mobile_no`.
- **No nulls anywhere:** 0 blank values in all 4 columns across all 4,999 rows.
- **No duplicates:** 0 exact-duplicate rows, 0 repeated emails. Email is unique per applicant.
- **date_of_birth — 4 formats, all disambiguable by separator + year position:**
  | format | count | evidence |
  |---|---|---|
  | `YYYY-MM-DD` (dash, year first) | 1,266 | unambiguous |
  | `YYYY/MM/DD` (slash, year first) | 1,260 | unambiguous |
  | `MM/DD/YYYY` (slash, year last) | 1,254 | max(field1)=12; 760 rows have field2>12 → field1=month |
  | `DD-MM-YYYY` (dash, year last) | 1,219 | max(field2)=12; 735 rows have field1>12 → field1=day |
  - The **separator carries the day/month convention**; 494 slash and 484 dash rows are
    individually ambiguous (both fields ≤ 12) and are resolved by the format family, not per-row.
  - Zero unparseable values; zero invalid calendar dates under this mapping.
  - Birth years span **1950-01-07 … 2018-12-25** (69 distinct years). No future dates.
- **mobile_no:** all numeric after stripping. Digit-length distribution:
  5 → 1,260 · 6 → 1,269 · 7 → 1,229 · **8 → 1,241**. No leading zeros, no `+65` prefixes.
  **304 values contain a single space** (e.g. `6655 1251`); raw string length is 9 for those.
  Must strip non-digits before the 8-digit test or those 304 valid numbers get wrongly rejected.
- **email:** all 4,999 are well-formed (single `@`, passes a standard regex).
  TLDs: com (3,007) · net (516) · biz (502) · info (491) · org (483).
  **ZERO emails literally end in `@emailprovider.com`/`.net`** — every domain is realistic
  (e.g. `smith.com`). See the key assumption below.
- **name:** 0 empty, 0 hyphens, 0 apostrophes, 0 digits, 0 stray whitespace — plain ASCII only.
  Token counts: 2 (4,798) · 3 (181) · 4 (20). Honorifics present:
  prefixes `Mr.` (43) `Dr.` (27) `Mrs.` (22) `Miss` (6) `Ms.` (6);
  suffixes `MD` (42) `DDS` (30) `DVM` (19) `PhD` (13) `Jr.` (8) `III` (3) `II` (2).
- **Honorific stripping is confirmed by the data, not guessed:** after removing the prefix/suffix
  sets above, **every one of the 4,999 names reduces to exactly 2 tokens**, and the email
  local-part equals `First_Last` for **4,999/4,999** rows. That is conclusive evidence that
  `first_name` = first core token and `last_name` = last core token.

## Key assumptions / decisions
- **Email rule (the big one).** The rule has two halves, and only one is decidable by a library:
  - *(a) well-formedness* — use **`email-validator`** (RFC 5322 + IDNA). All 4,999 rows pass, so
    it is not a discriminator, but it is the correct tool and beats a hand-rolled regex.
  - *(b) which domains count* — no library can decide this; `emailprovider` is a placeholder.
    Implemented as config `EMAIL_DOMAIN_POLICY`, all three modes runnable:

  | mode | rule | rows passing email check |
  |---|---|---|
  | `literal` | ends exactly `@emailprovider.com` / `.net` | **0** |
  | **`tld`** *(default)* | TLD is `.com` or `.net`, domain name free | **3,523** → 706 pass all 4 checks |
  | `provider_allowlist` | domain in curated real-provider set (gmail/hotmail/yahoo/…) | **0** |

  Only `tld` yields a non-empty successful folder. `provider_allowlist` is retained so the docs
  can *demonstrate* — reproducibly — that the "real email provider" reading rejects 100% of rows.
- **Why `provider_allowlist` fails:** all 3,351 distinct domains are Faker surname domains
  (`smith.com`, `johnson.com`, `martinez.com`, …). Zero gmail/hotmail/yahoo/outlook/icloud/aol/
  proton/gmx/zoho/yandex.
- **Do NOT use `check_deliverability` / MX lookups.** Tested: 11 of 15 sampled domains have live
  MX records (`miller.com` → Google, `brown.com` → Outlook, `smith.com` → none). These are real
  registered domains, so the result is arbitrary, varies with live DNS, needs 3,351 lookups per
  batch, and is not reproducible by the grader. Disqualifying for a deterministic batch pipeline.
- **"Over 18 as of 1 Jan 2022":** cutoff is **born on or before 2003-12-31**
  (equivalently `dob < 2004-01-01`). Someone born 2004-01-01 turns exactly 18 on 2022-01-01,
  which is not *over* 18. **Immaterial on this data:** 0 rows have dob = 2004-01-01, so the
  strict and inclusive readings give the identical count (3,936). No need to agonise over it —
  just state the reading and move on.
- **Name splitting:** strip known honorific prefixes/suffixes, then `first_name` = first remaining
  token, `last_name` = last remaining token. Matters because the membership ID uses `last_name`.
  Validated against the email local-part for all 4,999 rows (see data profile).
- **Membership ID hash:** SHA256 hex digest of the `YYYYMMDD` string, first 5 hex chars.
- **Membership IDs are NOT unique.** `<last_name>_<sha256(YYYYMMDD)[:5]>` collides whenever two
  applicants share a surname *and* a birthday. Confirmed in this data:
  `Kenneth Williamson` (`10-03-1954`) and `Bethany Williamson` (`1954/03/10`) both mint
  `Williamson_2b72a` — 705 distinct IDs from 706 successful applications.
  Consequence for Section 2: **do not use `membership_id` as the sole primary key**; use a
  surrogate key and treat `membership_id` as a natural-but-non-unique business attribute
  (or document the collision explicitly). Also a nice cross-check that `DD-MM-YYYY` and
  `YYYY/MM/DD` parse to the same date.

## Expected outputs under the assumed rules (regression targets)
Recomputed independently of the pipeline — use these to sanity-check any implementation.
| check | passing rows |
|---|---|
| mobile is exactly 8 digits (after stripping spaces) | 1,241 |
| email domain ends `.com` or `.net` | 3,523 |
| name non-empty | 4,999 |
| over 18 as of 2022-01-01 | 3,936 |
| **all four → SUCCESSFUL** | **706** (14.1%) |
| **any failure → UNSUCCESSFUL** | **4,293** |

Under the *literal* `@emailprovider.com/.net` reading the successful count is **0**, which is
why that reading is rejected.

## Delivery status
| # | Deliverable | Status |
|---|---|---|
| 1 | Section 1 — data pipeline | **Done.** 4,999 → 706 successful / 4,293 unsuccessful; 124 tests; Airflow DAG verified in Docker from a clean clone |
| 2 | Section 2 — PostgreSQL database + ER diagram + SQL | **Done.** Dockerfile on `postgres:16`, 5 tables + totals view, deterministic seed (706 real members, 180,504 line items), both queries measured, Mermaid ER diagram |
| 3 | Section 3 Design 1 — RBAC | **Done.** Group/login roles in `04_roles.sql`, applied on container init; 21/21 access cases proven against the live database |
| 4 | Section 3 Design 2 — GCP image-processing architecture | **Done.** draw.io + PNG + Mermaid diagrams, detailed design doc, 53-resource Terraform validated (never applied) |

## PENDING CLEANUP — do this only after all four deliverables are done
The user has decided (2026-07-23) to retire the AI-tooling scaffold before submission, but
**not until every section is complete**, since these files are still working artifacts:
- **Keep** `docs/superpowers/specs/2026-07-23-section1-pipeline-design.md` — a genuine design
  document; the final reviewer rated it an asset. Move it to a plainly-named `docs/design/` path.
- **Delete** `docs/superpowers/plans/` — execution scripts (checkboxes, literal `git commit`
  blocks), not design artifacts.
- **Delete** `CLAUDE.md` (this file) and `.superpowers/`.
- **Leave commit trailers alone.** Stripping `Co-Authored-By` / `Claude-Session` would rewrite
  every commit SHA for cosmetic gain.

## Settled decisions (confirmed with the user)
| Area | Decision |
|---|---|
| Section 1 stack | **polars** + `requirements.txt` (pinned). Verified installing on Python 3.14.3: polars **1.43.0**, email-validator **2.3.0** |
| Email validation | `email-validator` for RFC syntax + `EMAIL_DOMAIN_POLICY` config, default `tld` |
| Scheduling | **Dockerised Airflow** (not cron) |
| Section 3 cloud | **GCP** |
| Design 2 Kafka | Self-hosted on company-controlled compute — the brief's "managed by the company's engineers" rules out a provider-operated Kafka. GKE + Strimzi recommended over a bare GCE VM (rolling upgrades, multi-zone HA, autoscaling, declarative config — the brief grades on HA/Elastic/Manageability) |

## Environment constraints (this machine)
- Python **3.14.3** via pyenv. `pandas`/`polars` not preinstalled — create a venv and install from
  `requirements.txt`. Confirmed working: `polars==1.43.0`, `email-validator==2.3.0`.
- **Docker is working** (WSL integration enabled 2026-07-23): Docker **28.3.3**,
  Compose **v2.39.2-desktop.1**, 16 CPUs / 15.3 GiB, socket at `/var/run/docker.sock`.
  Both Dockerised Airflow (Section 1) and Postgres (Section 2) can be **actually run and
  verified** — so never ship a container claim that wasn't executed.
  (If `docker info` ever returns *"could not be found in this WSL 2 distro"*, WSL integration got
  turned off: Docker Desktop → Settings → Resources → WSL Integration → enable → Apply & Restart.)

## Open questions to settle before coding
1. Does an unsuccessful row still get its `first_name`/`last_name`/`YYYYMMDD`/`above_18` columns
   populated? (Assume **yes** — the brief lists formatting as applying to "datasets", and
   downstream teams need readable rejects.)
2. Does the unsuccessful output carry a rejection-reason column? Not required by the brief,
   but cheap and obviously useful. (Assume **yes**.)

## Conventions

### Record every assumption in `assumptions.md` — this is not optional
`assumptions.md` at the repo root is the single register of judgment calls across all four
deliverables. **Whenever you resolve an ambiguity in the brief, or pick a reading the brief does
not settle, add an entry there in the same change that implements it.** Never resolve an ambiguity
silently, and never leave the register trailing the code.

Each entry uses the same five headings, in this order:

| Heading | Contains |
|---|---|
| **Ambiguity** | What the brief does *not* settle. State it neutrally. |
| **Decision** | What the code actually does. |
| **Evidence** | Why — measured from the data wherever possible, with counts. |
| **If wrong** | The honest blast radius. Quantify it if it can be quantified. |
| **Verify** | A command a grader can run to reproduce the evidence. |

Rules for the register:
- **Quantify the consequence.** "121 of 706 membership IDs would change" beats "IDs might differ".
- **Distinguish proven from assumed.** If part of a call is derived from the data and part is
  inference, say which is which — see A3, where the day/month order is proven but format-family
  homogeneity is assumed.
- **Every `Verify` command must actually run.** Execute it before committing it. A broken
  reproduction command is worse than none.
- **Record rejected alternatives too**, with the reason — e.g. MX/deliverability checking under
  A1. Showing what was considered and dismissed is most of the value.
- Assumptions still awaiting the user's decision are marked as such, not quietly adopted.

### Engineering
- Section 1 in Python with **polars** (see Settled decisions); deterministic, idempotent,
  re-runnable per hourly batch.
- Keep raw inputs immutable; write cleaned/derived data to separate output folders.
- Prefer explicit, well-commented cleaning steps over clever one-liners (readability is graded).
- Never guess at malformed input. Reject it with a reason so the failure is visible and countable;
  a silent mis-parse is worse than a rejected row.
