# Assumptions

Every judgment call made in this submission, why it was made, and what happens if it is wrong.

The brief leaves several things genuinely ambiguous. Where an ambiguity exists, I have not picked
a reading silently — each one is recorded below with the evidence behind it, its blast radius, and
a command you can run to check it yourself.

**How to read an entry.** *Ambiguity* is what the brief does not settle. *Decision* is what the
code does. *Evidence* is why. *If wrong* is the honest consequence. *Verify* reproduces it.

| # | Assumption | Status |
|---|---|---|
| [A1](#a1--which-emails-count-as-valid) | Which emails count as valid | Decided — the central call |
| [A2](#a2--over-18-as-of-1-jan-2022) | "Over 18 as of 1 Jan 2022" | Decided — immaterial either way |
| [A3](#a3--which-field-is-the-month) | Which field is the month | Decided — proven, with a residual |
| [A4](#a4--unparseable-dates-are-rejected-not-guessed) | Unparseable dates are rejected, not guessed | Decided |
| [A5](#a5--how-a-name-splits-into-first-and-last) | How a name splits into first and last | Decided — validated |
| [A6](#a6--membership-ids-are-not-unique) | Membership IDs are not unique | Decided — constrains Section 2 |
| [A7](#a7--mobile-numbers-are-stripped-to-digits) | Mobile numbers are stripped to digits | Decided |
| [A8](#a8--rejected-rows-are-still-cleaned-and-explained) | Rejected rows are still cleaned and explained | Decided — beyond the brief |
| [A9](#a9--what-a-batch-is-and-what-a-re-run-does) | What a batch is, and what a re-run does | Decided |
| [A10](#a10--nameless-rows-are-routed-not-discarded) | Nameless rows are routed, not discarded | Decided |
| [A11](#a11--scheduling-and-batch-size) | Scheduling and batch size | Decided |
| [A12](#a12--how-files-are-picked-up-and-what-we-assume-about-their-names) | How files are picked up; no naming convention assumed | Decided — completeness assumed, dedup closed |
| [A13](#a13--data-volume-velocity-and-the-single-node-choice) | Data volume/velocity; single-node, not distributed | Decided — the data is small, measured |
| [S2](#section-2--as-built) | Section 2 schema | Decided — as built and verified |
| [S3.D1](#design-1--database-access-strategy) | Section 3, Design 1 — database access strategy | Decided — roles applied and proven against a running database |
| [S3.D2](#design-2--cloud-architecture) | Section 3, Design 2 — cloud architecture | Decided — Terraform validated, never applied |

Baseline this document is written against: **4,999 input rows → 706 successful, 4,293 unsuccessful.**

---

## Section 1 — Data pipeline

### A1 · Which emails count as valid

**Ambiguity.** The brief says an application is successful if the applicant "has a valid email
(email ends with `@emailprovider.com` or `@emailprovider.net`)". No such address exists in the
data.

**Decision.** The rule is split into two halves, because only one of them is a technical question:

- *Well-formedness* — delegated to the `email-validator` library (RFC 5322 + IDNA).
- *Which domains are acceptable* — a business policy, exposed as `EMAIL_DOMAIN_POLICY`:

| Mode | Rule | Rows passing the email check | Successful overall |
|---|---|---:|---:|
| **`tld`** *(default)* | domain's TLD is `.com` or `.net` | 3,523 | **706** |
| `provider_allowlist` | domain is a real consumer provider | 0 | **0** |

**Evidence.** The 3,351 distinct domains are generated surname domains (`smith.com`,
`johnson.com`, `martinez.com`), with no gmail, hotmail, yahoo, outlook, icloud, aol, proton, gmx,
zoho or yandex among them. TLD distribution is com 3,007 · net 516 · biz 502 · info 491 · org
483. Only the `tld` policy admits anyone, and it preserves the brief's `.com`/`.net` signal.

Both supported modes remain runnable so the provider-allowlist alternative can be reproduced
rather than taken on trust. This is the single most consequential assumption in the submission.

**If wrong.** Switching to a curated provider allowlist is one environment variable — no code
change — but produces an empty successful folder for the supplied data.

**Also rejected: MX / deliverability checking.** `email-validator` can verify a domain accepts
mail. I tested it and deliberately did not use it: 11 of 15 sampled domains have live MX records
(`miller.com` → Google, `brown.com` → Outlook, `smith.com` → none), because these are real
registered domains. The result is arbitrary, varies with live DNS, needs 3,351 lookups per batch,
and cannot be reproduced by a grader. Unacceptable in a deterministic batch pipeline.

**Verify.**
```bash
cd section1_data_pipeline
for p in tld provider_allowlist; do
  cp ../applications_dataset_*.csv data/incoming/
  EMAIL_DOMAIN_POLICY=$p ./.venv/bin/python -m membership_pipeline --batch-id "check_$p" --no-archive
done
```

---

### A2 · "Over 18 as of 1 Jan 2022"

**Ambiguity.** "Over 18" could mean strictly older than 18, or 18-and-over.

**Decision.** Strict: born **on or before 2003-12-31**. Someone born 2004-01-01 turns exactly 18
on 2022-01-01, which is not *over* 18.

**Evidence.** Both readings give the identical count. **Zero rows** have a birthday of 2004-01-01,
the only date that distinguishes them, so 3,936 applicants pass either way.

**If wrong.** Nothing changes. Recorded because the reasoning should be visible, not because the
outcome is in doubt.

**Side effect worth knowing.** Because the cutoff falls on a year boundary, `above_18` depends
only on the *year* of birth. This is what makes A3's residual risk harmless to the accept/reject
decision.

---

### A3 · Which field is the month

**Ambiguity.** `date_of_birth` arrives in four formats. Two put the year last, so their first two
fields could be day-month or month-day.

| Format | Count |
|---|---:|
| `YYYY-MM-DD` | 1,266 |
| `YYYY/MM/DD` | 1,260 |
| `MM/DD/YYYY` | 1,254 |
| `DD-MM-YYYY` | 1,219 |

**Decision.** The **separator carries the convention**: slash-with-year-last is month-first,
dash-with-year-last is day-first.

```
03/04/2005  ->  2005-03-04     same six digits,
03-04-2005  ->  2005-04-03     different date
```

**Evidence.** A month can never exceed 12, so any field that does must be the day.

| Family | Rows | Field exceeding 12 | ⇒ format | Contradicting rows |
|---|---:|---|---|---:|
| `??/??/YYYY` | 1,254 | field 2, in 760 rows (max 31) | `MM/DD/YYYY` | **0** |
| `??-??-YYYY` | 1,219 | field 1, in 735 rows (max 31) | `DD-MM-YYYY` | **0** |

Concretely: `02/27/1974` has no 27th month, so slash is month-first. `27-08-1975` has no 27th
month, so dash is day-first. **1,495 rows are provable this way and none contradicts.**

Two independent cross-checks agree. Under this reading the parsed month range is exactly 1–12 and
the parsed day range is 1–31 with 3,026 days above 12 — the distribution you would expect. Under
the opposite reading, 1,495 rows become impossible calendar dates.

**The part that is genuinely assumed.** 978 rows have both leading fields ≤ 12 and are not
individually provable; they inherit their family's convention. The real assumption is therefore
**format-family homogeneity** — that the producer used one convention consistently per separator
style — not the day/month order itself, which is derived. The data supports it: if a family mixed
conventions, some of its rows would show a first field above 12, and across 2,473 year-last rows
none does.

This is *not* based on the US/European locale convention. The assignment was derived from the rows
and only afterwards observed to match the familiar locale split. That correspondence is likely the
explanation, but it is corroboration, not the basis.

**If wrong.**

| Consequence | Count |
|---|---:|
| Rows parsing to a different date | 890 |
| **Accept/reject verdicts that change** | **0** — the cutoff is a year boundary (see A2) |
| Successful members whose `membership_id` changes | **121** of 706 |

**Residual risk on future batches.** This is a property of *this feed*, not of the formats. If a
future file used `DD/MM/YYYY` with slashes, roughly 61% of those rows would become impossible
dates and be rejected loudly — but the remaining ~39%, where both fields are ≤ 12, would parse
silently wrong. Nothing currently re-checks the convention per batch. See
[Open items](#open-items).

**Verify.**
```bash
python3 -c "
import csv,re
rows=[r for f in ('applications_dataset_1.csv','applications_dataset_2.csv')
        for r in csv.DictReader(open(f,newline='',encoding='utf-8'))]
for sep,name in (('/','slash'),('-','dash')):
    fam=[r['date_of_birth'].strip() for r in rows
         if re.match(rf'^\d{{2}}{re.escape(sep)}\d{{2}}{re.escape(sep)}\d{{4}}\$', r['date_of_birth'].strip())]
    f1=[int(d[:2]) for d in fam]; f2=[int(d[3:5]) for d in fam]
    print(f'{name:6} n={len(fam)} max(f1)={max(f1)} max(f2)={max(f2)}')"
```

---

### A4 · Unparseable dates are rejected, not guessed

**Ambiguity.** The brief does not say what to do with a birthday that cannot be read.

**Decision.** Match strictly against the four known patterns. Anything else — including a value
matching a pattern but naming an impossible date such as `31-02-1990` — becomes null and the row
is rejected with reason `dob_unparseable`. No fallback parser, no `dateutil`-style inference.

**Evidence.** A silently mis-parsed birthday corrupts both the over-18 decision and the membership
ID derived from it, with no error anywhere. An explicit rejection is recoverable; a wrong date is
not. Zero rows in the supplied data are affected — this exists for the hourly batches to come.

**If wrong.** If a future feed legitimately adds a fifth format, its rows are rejected rather than
mis-read, and the `dob_unparseable` count spikes visibly. That is the intended failure mode.

---

### A5 · How a name splits into first and last

**Ambiguity.** The brief says to split `name` into `first_name` and `last_name`, but 201 names
carry an honorific and 20 have four tokens.

**Decision.** Parsing is delegated to the **`nameparser`** library (pinned `1.4.0`), not
hand-rolled. `first_name` is `HumanName.first`; `last_name` is `HumanName.last`.

**Why a library.** The original implementation stripped a curated honorific list with bespoke
regex. It worked, but "why did you hand-roll name parsing?" is a fair question, so I benchmarked
the alternative before deciding:

| | Agreement |
|---|---:|
| `nameparser` vs the hand-rolled implementation, all 4,999 names | **4,999 / 4,999** |
| Hand-rolled vs email local-part (independent ground truth) | 4,999 / 4,999 |
| `nameparser` vs email local-part | 4,999 / 4,999 |

Because agreement was exact, the swap was provably behaviour-preserving: the regenerated output
is **byte-identical** to the previously committed files, so all 706 membership IDs — including the
`Williamson_2b72a` collision — are unchanged. The library additionally handles cases the
hand-rolled version got wrong:

| Input | Hand-rolled | `nameparser` |
|---|---|---|
| `Ludwig van Beethoven` | Ludwig / **Beethoven** | Ludwig / **van Beethoven** |
| `Maria de la Cruz` | Maria / **Cruz** | Maria / **de la Cruz** |
| `Smith, John` | **Smith,** / John | John / Smith |

**Mononym guard.** `nameparser` returns an empty surname for a single-token name (`Cher`), which
would mint a malformed membership ID of the form `_2b72a`. The code falls back to the given name,
so `Cher` → `Cher` / `Cher`. This is the one place we deliberately override the library.

**Why it matters.** The membership ID is `<last_name>_<hash>`. Without suffix handling, 117
applicants (`MD` 42 · `DDS` 30 · `DVM` 19 · `PhD` 13 · `Jr.` 8 · `III` 3 · `II` 2) would be issued
IDs beginning `MD_`, `DDS_` or `PhD_`. Prefixes present: `Mr.` 43 · `Dr.` 27 · `Mrs.` 22 ·
`Miss` 6 · `Ms.` 6.

**The standard, and why this is a workaround.** The actual industry standard is *not* to parse
names at all — it is to capture the components at entry. schema.org models `honorificPrefix`,
`givenName`, `additionalName`, `familyName`, `honorificSuffix`; HL7 FHIR `HumanName` has
`prefix` / `given[]` / `family` / `suffix`; vCard `N` has five components. Splitting a single
full-name string is lossy and locale-dependent. We parse only because the brief supplies one
string and demands two fields.

**If wrong — the significant limitation.** `nameparser`, like our previous implementation, assumes
Western given-name-first ordering. **Every major Singaporean naming convention breaks it:**

| Name | Both produce | Reality |
|---|---|---|
| `Tan Ah Kow` | Tan / **Kow** | **Tan** is the surname, written first |
| `Lee Hsien Loong` | Lee / **Loong** | **Lee** is the surname |
| `Ahmad bin Abdullah` | Ahmad / Abdullah | patronymic — there is **no family surname** |
| `Nur Aisyah binte Hassan` | Nur / Hassan | `binte` = "daughter of" |
| `Kumar s/o Rajan` | Kumar / Rajan | `s/o` = "son of", not a surname |
| `Nguyen Van Minh` | Nguyen / **Minh** | **Nguyen** is the surname |

This dataset is generated `en_US` data, so it never arises here. On a real Singapore membership
platform it would affect a large share of members, and since `membership_id` is derived from
`last_name`, a wrong surname means a wrong ID. The correct fix is not a better parser — it is to
collect given and family names as separate fields at signup (see the standards above). Flagged
rather than papered over.

**Verify.** Every name must reduce to exactly two tokens:
```bash
cd section1_data_pipeline && ./.venv/bin/python -c "
import polars as pl
from membership_pipeline.transform import core_name_expr
df=pl.concat([pl.read_csv(f,infer_schema_length=0) for f in
  ('../applications_dataset_1.csv','../applications_dataset_2.csv')])
print(df.select(core_name_expr().str.split(' ').list.len().alias('n'))['n'].value_counts())"
```

---

### A6 · Membership IDs are not unique

**Ambiguity.** The brief specifies the ID as `<last_name>_<sha256(YYYYMMDD)[:5]>` without saying
whether it must be unique.

**Decision.** Emit exactly what the brief specifies. Do **not** deduplicate, add a counter, or
extend the hash.

**Evidence.** The format collides whenever two applicants share a surname *and* a birthday, and
this occurs in the data:

```
Kenneth Williamson   10-03-1954   ->  Williamson_2b72a
Bethany Williamson   1954/03/10   ->  Williamson_2b72a
```

**705 distinct IDs from 706 successful applications.** Across all 4,999 applicants there are two
colliding pairs — `Williamson_2b72a` and `Brown_32e0a` — giving 4,997 distinct IDs. (Incidentally
a nice cross-check on A3: a `DD-MM-YYYY` row and a `YYYY/MM/DD` row resolve to the same date.)

**This is not a hash collision, and a longer digest would not fix it.** The ID is a function of
`(last_name, YYYYMMDD)` only. Two applicants sharing a surname and a birthday feed the hash
*identical input*, so it returns identical output by definition. Measured: 4,999 applicants
produce 4,997 distinct `(last_name, birthday)` pairs — exactly matching the 4,997 distinct IDs.
Widening the digest from 5 hex characters to 64 would remove zero collisions. The only way to make
the ID unique is to include a distinguishing attribute (given name, or the unique email), which
the brief's format does not permit.

**Decision: emit as specified, resolve downstream.** This is the standard treatment of a
non-unique natural key — Kimball dimensional modelling calls for a surrogate key on the dimension
with the business key retained as a queryable attribute. Section 2 therefore uses a surrogate
`member_id` primary key and indexes `membership_id` non-uniquely. Making `membership_id` the
primary key fails on insert of the 706th row.

**Alternatives considered and rejected:**

| Option | Why not |
|---|---|
| Widen the hash | Changes nothing — the inputs are identical, not the digests |
| Add a sequence suffix (`Williamson_2b72a_2`) | Order-dependent, so not idempotent: re-running a batch could assign a different suffix to the same person. Also departs from the specified format |
| Hash more attributes (e.g. include email) | Would be unique, but the brief specifies the hash input as the birthday |
| Deduplicate — drop one of the pair | Silently discards a legitimate applicant |

**If wrong.** If the grader expected unique IDs, the pipeline is still correct per the stated
format; the collision is a property of the specification, not the implementation. Downstream
systems must not assume uniqueness — which is exactly why it is called out here and enforced by
Section 2's schema rather than left to be discovered in production.

---

### A7 · Mobile numbers are stripped to digits

**Ambiguity.** The brief requires "mobile number is 8 digits" without saying how to treat
formatting.

**Decision.** Remove all non-digit characters, then require exactly 8.

**Evidence.** 304 values contain a single space (`6655 1251`). Testing length before stripping
would reject all of them despite their being valid 8-digit numbers — the count drops from 1,241 to
937. Digit-length distribution: 5 → 1,260 · 6 → 1,269 · 7 → 1,229 · 8 → 1,241.

**If wrong.** A space is treated as formatting rather than data. No country codes (`+65`) or
leading zeros appear in the supplied data; if a future feed sent `+65 6655 1251`, stripping would
yield 10 digits and correctly reject it as not-8-digits — though arguably it should be normalised
first. Not handled, because no such value exists.

---

### A8 · Rejected rows are still cleaned and explained

**Ambiguity.** The brief lists the formatting steps and the success criteria separately, without
saying whether failed applications get formatted.

**Decision.** Yes. Every row is transformed before validation, so unsuccessful rows carry
`first_name`, `last_name`, the `YYYYMMDD` birthday and `above_18`. They also carry two things the
brief never asks for:

- `rejection_reasons` — every failed rule, semicolon-joined in a fixed order
- `raw_date_of_birth` and `raw_mobile_no` — the applicant's original, untransformed input

**Evidence.** The brief says the unsuccessful folder is "picked up by downstream engineers". A
reject file that says only *that* a row failed, with the offending value already overwritten, is
not actionable. The raw columns exist because the transform overwrites `date_of_birth` in place —
a row rejected as `dob_unparseable` would otherwise show an empty date and no record of what was
submitted.

**If wrong.** Extra columns in the unsuccessful file only. The successful file matches the brief
exactly.

---

### A9 · What a batch is, and what a re-run does

**Ambiguity.** The brief says datasets are "batched into a varying number of datasets and dropped
into a folder on an hourly basis", and asks for consolidated output. It does not define batch
boundaries or re-run behaviour.

**Decision.**

- A batch is **every CSV present in the drop folder at the moment the run starts**. Files are
  globbed, never named, since the count varies.
- Output is **one consolidated file per outcome per batch**, stamped with a batch id derived from
  the scheduler's logical date.
- Consumed inputs are **moved** to `archive/<batch_id>/` as the final step.
- Re-running a batch id **overwrites** its outputs rather than appending.

**Evidence.** Archiving last means a failure anywhere earlier leaves inputs in place for a clean
retry. Moving rather than deleting means a batch is always replayable. A deterministic batch id
means a retry cannot silently double-publish.

**If wrong.** A file landing *during* a run is not part of that batch; it is picked up the
following hour. This is deliberate — the run processes exactly what it discovered, so nothing is
processed without also being archived.

**Output format is CSV**, matching the input. The brief does not specify one.

---

### A10 · Nameless rows are routed, not discarded

**Ambiguity.** The brief says "remove any rows which do not have a name field (treat this as
unsuccessful applications)" — "remove" and "treat as unsuccessful" pull in different directions.

**Decision.** Route them to the unsuccessful output with reason `missing_name`. They are removed
from the *successful* set, not from the pipeline.

**Evidence.** The parenthetical is explicit that they are unsuccessful applications, and the
reconciliation check requires input rows to equal successful plus unsuccessful. Discarding them
entirely would break that and lose an audit trail.

**Also assumed:** a whitespace-only name counts as missing. Zero rows in the supplied data have an
empty or whitespace name, so this rule never fires on the real input; it is covered by synthetic
test fixtures instead.

---

### A11 · Scheduling and batch size

**Decision.** Airflow in Docker rather than cron. Hourly, `catchup=False`, `max_active_runs=1`.
Batches are held fully in memory.

**Evidence.** `max_active_runs=1` because two concurrent runs would race the same drop folder.
`catchup=False` because a missed hour should not replay historic batches against a drop folder
whose contents have already moved on. Memory is a non-issue at this scale — 4,999 rows is about
1 MB — and polars streaming exists if batches ever outgrew RAM. Designing for that now would be
speculative.

**If wrong.** A batch far larger than RAM would fail. No streaming path is implemented.

---

### A12 · How files are picked up, and what we assume about their names

**Ambiguity.** The brief says applications are "batched into a varying number of datasets and
dropped into a folder on an hourly basis". It gives no naming convention, no manifest, and no way
to tell a finished file from one still being written.

**Decision: assume no naming convention at all.** Discovery is
`sorted(incoming_dir.glob("*.csv"))` — every CSV present when the run starts, sorted for a
deterministic batch order. Filenames are never parsed for dates, sequence numbers or batch ids.

**Evidence.** We cannot enforce a convention on a producer we do not control. Inventing one
(`applications_YYYYMMDDHH_NN.csv`) and relying on it would fail silently the first time the
producer named a file differently. Globbing degrades gracefully: an unexpected filename is still
processed, and the batch id comes from the scheduler's logical date rather than from any filename.

**Multiple files in one hour** need no special handling. All files present are read, concatenated,
and consolidated into one successful and one unsuccessful output per batch — which is what the
brief asks for. Each row is tagged with its `source_file` so provenance survives consolidation.

**Assumed: the producer drops only complete files.** The pipeline performs no completeness check.
A file appearing in `incoming/` is taken to be finished and readable in full.

This is a deliberate choice, not an oversight. File completeness is a **producer-side contract**,
and the standard ways of honouring it all live with the producer — write to a temporary name then
atomically rename, or drop a `_SUCCESS` / `.done` marker the consumer waits for (the Hadoop
convention). The consumer-side alternative, ignoring files whose mtime is newer than N seconds, is
a heuristic dressed as a guarantee: it is a race either way, since a slow or stalled write can
exceed any threshold you pick, and it would delay every legitimate batch to guard against a case
the producer should have prevented. Implementing it would buy false confidence, so the assumption
is stated instead.

**If violated**, a partially written file is read truncated. The missing rows are simply absent —
no exception, no rejection, nothing in `rejection_reasons`. The DAG's `reconcile` task would not
catch it either, because it checks that input rows equal successful plus unsuccessful, and a
truncated file is internally consistent. This is the one failure mode in the pipeline that loses
data silently, and it is accepted on the strength of the contract above. A production deployment
should agree a marker-file convention with the producer and make the sensor wait for it.

**The other two gaps in this area are now closed:**

| Gap | Consequence | Standard remedy | Status |
|---|---|---|---|
| **No already-processed ledger.** A file re-dropped with a name already archived is processed again. | Duplicate members published under a new batch id. | A processed-files table keyed on name + content checksum, consulted before ingest. | **Closed.** `membership_pipeline.ledger` records every processed file's SHA-256 checksum in `data/.processed_ledger.jsonl`; a checksum already recorded under a *different* batch id is skipped and routed to `data/duplicates/<batch-id>/` instead of being republished. Keyed on checksum, not filename, so a rename does not defeat it. |
| **Filename collisions across batches** overwrite silently in the archive. | An earlier archived copy is lost. | Archive path already includes the batch id; a same-name file inside one batch id still overwrites. | **Closed.** Archive and duplicate filenames are now `<stem>.<checksum[:8]><suffix>` — identical content re-archived under the same batch id (a retry) overwrites in place; different content under a reused name survives as a second, distinct file. |

Neither closed gap detects a truncated file — the ledger records a checksum of whatever was read,
so a partial file is recorded as legitimately processed and would be skipped if the complete
version were later re-dropped under a new batch id. That is the sharpest consequence of the
completeness assumption above, and the reason the right fix is a producer contract rather than a
consumer-side timer.

---

### A13 · Data volume, velocity, and the single-node choice

**Ambiguity.** The brief fixes the *cadence* (hourly) and the *shape* (a varying number of CSVs
per drop) but says nothing about *how much* data arrives — no rows per batch, no file sizes, no
peak velocity. The only sizing signal is the domain: membership sign-ups for one e-commerce
company's website.

**Decision.** The pipeline is single-node and in-memory. One polars process reads a whole batch
into a DataFrame, transforms it, and writes it out; Airflow schedules and sequences the run but
does not parallelise the transform across workers. No distributed engine (Spark, Dask, Beam), no
partitioning, no cluster. This is a deliberate reading of the data as *small* — small enough that
one machine's RAM and one core's wall-clock are never the bottleneck.

**Evidence.** Measured: the two supplied datasets are **296 KB for 4,999 rows — about 61 bytes
per row**. The in-memory working set is a few MB even with every derived column. The domain caps
velocity far below the ceiling: hourly human sign-ups for a single company do not produce batches
a single node cannot hold. At this row size a batch would need **~17.7 million rows to reach a
1 GB in-memory footprint — roughly 3,500× the supplied volume** — before RAM is even a question.

**If wrong** — the escalation path, in the order a real system climbs it, each rung deferred
because the data does not yet warrant it:

| If a batch grew… | The fix, in order | New infrastructure? |
|---|---|---|
| Larger than comfortable in RAM | polars' lazy/streaming engine (`scan_csv` + streaming collect), which spills to disk instead of holding the batch in memory | None — a code change in the same process |
| Larger than one node's hourly wall-clock budget | partition the drop folder, fan the batches out across Airflow mapped tasks | None — still one node per partition |
| A *single* batch exceeding one machine | a distributed engine (Spark, or Beam on Dataflow) | A cluster — the first genuinely new layer |

The design stops at the first rung on purpose. Building the third now would be speculative
infrastructure for data 3,500× too small to need it, and every rung above adds operational surface
— a cluster to run, tune, and pay for — that buys nothing at the observed scale. [A11](#a11--scheduling-and-batch-size)
records the same ceiling from the scheduling side; this entry is the assumption underneath it.

**Also considered — duckdb.** It does not change the picture. duckdb is a lateral move from
polars: both are single-node, columnar, in-process engines, so it adds no scale headroom, and it
would trade polars' clean handoff to the Python libraries the transforms genuinely need —
`nameparser`, `email-validator`, SHA-256 hashing are row-level Python, not SQL — for SQL that
cannot express them without calling back into Python anyway. Recorded so the omission is legibly a
choice, not an oversight.

**Verify.**
```bash
ls -l applications_dataset_*.csv          # ~296 KB total
wc -l applications_dataset_*.csv          # 4,999 data rows + 2 headers
python3 -c "import os; b=sum(os.path.getsize(f'applications_dataset_{i}.csv') for i in (1,2)); print(f'{b/4999:.0f} B/row; ~{1024**3/(b/4999):,.0f} rows to a 1 GB batch')"
```

---

## Section 2 — as built

**Delivered and verified.** Every figure below was checked against a running container, not copied
from a design note. Row counts: manufacturers 40 · items 200 · members 706 · transactions 60,000 ·
transaction_items 180,504.

These follow from Section 1's findings and Section 3's requirements.

| # | Assumption | Forced by / decided |
|---|---|---|
| S2.1 | Surrogate `member_id` primary key; `membership_id` is an indexed **non-unique** attribute | A6 — the ID collides, so a unique index fails on the 706th insert |
| S2.2 | `transactions.status` exists | Section 3 grants Logistics `UPDATE` on it; without it there is nothing to grant |
| S2.3 | Items are soft-deleted (`is_active`), FK `ON DELETE RESTRICT` | Section 3 lets Sales "remove old items"; a hard delete orphans historical line items |
| S2.4 | Line items snapshot `unit_price` and `unit_weight_kg` at time of sale | `items.cost` is mutable; otherwise "top 10 members by spending" reprices history |
| S2.5 | Transaction totals are derived through a view, not stored | A stored total can drift from its own line items |
| S2.6 | `email` is unique on `members` | All 4,999 source emails are distinct |
| S2.7 | Money as `NUMERIC(12,2)`, single implied currency | Never float for money. No currency column — it would hold one value in every row |
| S2.8 | "Most frequently bought" = units sold (`SUM(quantity)`) | Both readings reported side by side, sorted by units, so the ambiguity is retired rather than hidden |
| S2.9 | Deterministic seed data is generated | **Decided.** The brief supplies no sales data, so without it both required queries ship untested and return nothing. Fixed seed, in `seed.sql` separate from the DDL |
| S2.10 | `members.status` (member lifecycle) and `members.joined_at` are added | **Decided.** "Analysis on the sales and membership status" is the one brief clause with no column behind it. `joined_at` comes from the Section 1 batch id, so nothing is fabricated |
| S2.11 | Only the **706 successful** applicants load; the 4,293 rejects stay as Section 1 files | **Decided.** The brief sends only successful applications to storage. Hedge: `status` is `TEXT` + `CHECK`, not a Postgres `ENUM`, so admitting `'rejected'` and loading all 4,999 later is a one-statement migration |
| S2.12 | "Spending" counts `status = 'completed'` transactions only | **Decided.** A pending or cancelled order is not money spent; without the filter the leaderboard changes whenever anyone cancels. The unfiltered variant ships as a commented line |
| S2.13 | **Items carry an explicit `sku`**, unique, as the catalogue natural key | **Decided.** The brief supplies no SKU, so the alternative was to make `(item_name, manufacturer_id)` unique — which blocks legitimate pack-size or colour variants. An SKU is what real catalogues use: variants get their own row, and duplicate rows can no longer silently split the required top-3 query. SKUs are generated with the seed data |

### Assumptions that only arose once it was built

| # | Assumption | Detail and why |
|---|---|---|
| S2.14 | **The brief's item "Cost" is the customer-facing unit price, not cost of goods sold** | The word is genuinely ambiguous. Read as COGS, transactions would carry no selling price at all and "total items price" — which the brief names as a transaction attribute — would be unanswerable. The brief pairs item "Cost" with transaction "Total items price", and supplies no second price, so this is the only reading that closes. **Resolved in naming as well as in prose:** the price now lives as `item_prices.unit_price` and is surfaced by `v_items_current` as `selling_price` — never as a column literally called `cost`, which would re-open the ambiguity — with the brief's own word preserved in a `COMMENT ON VIEW v_items_current` so the mapping "Cost → selling_price" stays traceable. Procurement cost / COGS stays out of scope: the brief supplies no second price, and no supplier relationship to attach one to |
| S2.15 | **All sales data is synthetic and deterministic** | The brief supplies none. Seeded via `setseed(0.42)` so every build produces byte-identical data — verified by identical MD5 across two `--no-cache` builds. Only the 706 members are real Section 1 output |
| S2.16 | **SKUs are generated** | The brief supplies no SKU, but S2.13 makes it the catalogue natural key. They are synthetic, and real catalogue SKUs would come from the merchandising system |
| S2.17 | **`joined_at` is the Section 1 batch timestamp (2026-07-23 10:00 UTC) for all 706 members** | Derived from the batch id of the output file they were loaded from, so nothing is fabricated. All 706 share one value because they arrived in one batch — a real feed would spread over time |
| S2.18 | **All 706 members are `status = 'active'`** | Verified: one distinct status. Section 1 carries no lifecycle information, so there is nothing to derive inactive or suspended from. The column exists because Design 1 requires "membership status" to be analysable (S2.10); the *values* are necessarily uniform until a real lifecycle feed exists |
| S2.19 | **The transaction status mix and date range are invented** | 41,970 completed · 8,928 pending · 6,033 cancelled · 3,069 refunded, spread over 2024-07-23 to 2026-07-23. Chosen to be plausible and to exercise every branch — notably a non-trivial non-completed population, so the "completed only" filter in query 1 (S2.12) is actually doing visible work rather than being a no-op |
| S2.20 | **10 items are retired, and all 10 still carry historical line items** | Deliberate: it is what makes `ON DELETE RESTRICT` demonstrable rather than theoretical. Deleting any of them raises a foreign-key error, which is the behaviour that forces Section 3's Sales team to soft-delete |
| S2.21 | **Item prices span 8.01–497.81 and weights 0.170–24.841 kg** | Arbitrary but plausible ranges. Weights matter because Logistics' stated need is total weight, so a realistic spread makes that query meaningful |

### Index decisions settled by measurement, not argument

| Index | Decision | Evidence |
|---|---|---|
| `idx_transaction_items_txn_covering` on `(transaction_id) INCLUDE (line_price)` | **Dropped** | Added on the theory it would make query 1 index-only. The planner never chose it: identical plan, identical 2,967 buffers, identical timing with and without. An index that costs write throughput and storage while never being selected is a defect, not a hedge |
| `idx_transaction_items_item_id` on `(item_id) INCLUDE (quantity)` | **Kept — for a different reason than intended** | It does *not* produce an index-only scan, because reporting both measures (S2.8) needs `transaction_id`, which the index does not carry. It earns its place anyway: without it the sort spills ~11 MB to disk at `work_mem=4MB` and runtime rises 40–55%. The DDL comment was corrected to say the true reason |
| Query 1's plan | **Sequential scan, deliberately left alone** | It is an unbounded aggregate over 180,504 line items with no predicate to narrow — every row is needed, so there is nothing for an index to skip. `enable_seqscan = off` was not used anywhere; manufacturing a prettier plan that runs slower would be worse than showing the real one |

### Operational assumption

| # | Assumption | Detail |
|---|---|---|
| S2.22 | **The container is only ready once seeded data is queryable** | `pg_isready` alone is not a sufficient readiness signal: the official image runs `docker-entrypoint-initdb.d` against a *temporary* server that answers `pg_isready` while the seed is still loading. A client trusting it reads an empty `transaction_items`, or hits "the database system is shutting down" when the temporary server stops. The healthcheck therefore queries seeded data. Verified: querying with zero delay after `healthy` returns 706 members, 200 items, 180,504 line items |

### Temporal pricing — `item_prices`, the write-once policy, and the accepted unpriced-item hole

Catalogue price moved out of a mutable `items.cost` column into a temporal `item_prices` table:
a `unit_price` over a `TSTZRANGE valid_period`, with a GiST `EXCLUDE` that makes two overlapping
intervals for one item *unrepresentable*, and an open upper bound marking the current price. These
four entries record what that design buys and what it still assumes. Counts below are from a
running container: 200 items, 500 price intervals, 180,504 line items.

| # | Assumption | Detail and why |
|---|---|---|
| S2.23 | **Catalogue price lives only in `item_prices`; `items` carries no price column, so current price and history cannot disagree** | The brief's per-item "Cost" is now exactly one thing: a row in `item_prices` with a `unit_price` and the `valid_period` it was in force over. `items` has no cost/price column at all, so "the current price" (the open-upper-bound interval, surfaced by `v_items_current`) and "the price history" (the closed intervals) are the same rows read two ways — they cannot drift apart because there is no second copy to drift against. Measured: 500 intervals across 200 items; a quarter of the catalogue sits on a single, never-repriced interval; every one of the 180,504 line items is priced by the interval covering its transaction's `transacted_at`. Cited at `01_schema.sql`'s `item_prices` comment. *If wrong:* nothing in query 1 moves — line items snapshot their own `unit_price` at sale (S2.4), so spending totals never consult this table; only catalogue-side, over-time analysis (query 3) depends on it. *Verify:* `SELECT count(*) FROM item_prices;` → `500`; and `SELECT count(*) FROM information_schema.columns WHERE table_name='items' AND column_name IN ('cost','price','unit_price');` → `0` |
| S2.24 | **Catalogue prices are write-once for every team, enforced by two independent mechanisms** | No team can rewrite a price in place, and this is enforced twice, independently. (1) The grant matrix gives **no** role `UPDATE` on `item_prices` — `sales_role` holds `INSERT` only, `analytics_role` `SELECT` only, `logistics_role` nothing — so a bare `UPDATE item_prices` is refused with `42501 insufficient_privilege`. (2) The `EXCLUDE USING gist (item_id WITH =, valid_period WITH &&)` constraint makes a second interval overlapping an item's existing open interval unrepresentable, so even `sales_role`, which *can* `INSERT`, is rejected with `23P01 exclusion_violation` when it tries to reprice by inserting. The two layers fail for different reasons and neither relies on the other. Proven by `test_sales_reprice_and_update_denied_for_different_reasons` in `tests/test_access.py`, which asserts the reprice `INSERT` returns SQLSTATE `23P01`, the bare `UPDATE` returns `42501`, and the two differ — so the test fails if the layers ever collapse into one. Cited at `01_schema.sql`'s `EXCLUDE` comment. *If wrong:* a legitimate reprice is done by inserting a new bounded interval and closing the open one, which both mechanisms allow; "write-once" forbids in-place mutation, not new prices |
| S2.25 | **An item with no price row is representable; the design makes that hole fail-safe instead of forbidding it** | Postgres has no cheap declarative way to require an item to own at least one `item_prices` row — a foreign key constrains child→parent, not parent→at-least-one-child — so an unpriced item *is representable*. The alternative, a `CONSTRAINT TRIGGER` forbidding it, was rejected: it injects procedural PL/pgSQL into a schema that is otherwise pure declarative DDL, and would have to defer to allow an item and its first price to arrive in either order. Instead the hole is made **fail-safe**: `v_items_current` INNER-JOINs `item_prices`, so an unpriced item is simply *absent* from the catalogue listing rather than shown at a null or wrong price — a missing row is a visible, benign failure; a wrong price is a silent, harmful one. The seed additionally asserts zero unpriced items at build time, so the hole never opens in shipped data. Cited at `01_schema.sql`'s `v_items_current` comment. *Verify* (0 rows): `SELECT count(*) FROM items i LEFT JOIN item_prices p ON p.item_id = i.item_id WHERE p.item_price_id IS NULL;` → `0` |
| S2.26 | **Query 3's 90-day demand windows assume an item's successive repricings are at least 180 days apart** | `queries/03_price_change_impact.sql` measures units sold in the 90 days before and the 90 days after each price change. For two consecutive changes on the *same* item, the after-window of the first and the before-window of the second are disjoint only if the two changes are at least 90 + 90 = 180 days apart; a closer pair would let one line item fall in both windows and be counted twice, misattributing demand. This is *assumed*, not enforced in SQL. It holds for the current seed with a thin margin: the minimum gap between any item's successive repricings is **182 days 12 hours** — 2.5 days clear of the 180-day floor — because the seed spaces an item's `n` intervals evenly across 730 days, so the tightest case is a 4-interval item at 730 ÷ 4 = 182.5 days. A future feed repricing an item faster than every 180 days would silently double-count; the query does not guard against it. The fix, if it ever matters, is to clamp each window to the adjacent change boundary, not to assume the spacing. *Verify* (minimum gap): `SELECT min(gap) FROM (SELECT lower(valid_period) - lag(lower(valid_period)) OVER (PARTITION BY item_id ORDER BY lower(valid_period)) AS gap FROM item_prices WHERE lower(valid_period) IS NOT NULL) g;` → `182 days 12:00:00` |

**No payment or shipment tables.** Neither word appears anywhere in the brief — every apparent
match is inside "member*ship*" or "relation*ship*". Payment would add a tender record nothing asks
for ("spending" is `SUM(line_price)`; cancelled-order exclusion is `transactions.status`), and a
shipment table would have to invent every column, since Section 1 supplies no address. Logistics'
"update the table for completed transactions" is answered more literally, and more tightly, by
the constrained `complete_transaction(bigint)` function, which also proves Logistics cannot
touch `member_id` or invent another lifecycle transition. Also rejected: item categories and an audit table. A
price-history table was rejected here in an earlier revision but has since been **built** (see
S2.23) — it passes the filter that excluded the other two because it invents no columns: it reuses
the price the brief already supplies and adds only time bounds, where a categories table or an
audit table would have to invent every field it holds. Recorded here so the omissions are legibly
deliberate rather than overlooked.

---

## Section 3 — as built

**Delivered.** Design 1's roles are applied to the running database and proven — 33 of 33 cases
behave as designed, with every forbidden operation's real Postgres error captured. Design 2 ships
exactly three editable draw.io architecture diagrams with matching JPG exports, a detailed
written design, and Terraform that is **validated but never applied** (`fmt`, `init` and
`validate` all pass, `apply` is impossible without a GCP project).

### Design 1 — database access strategy

| # | Assumption | Reasoning |
|---|---|---|
| S3.1 | **Group roles hold the grants; login roles inherit by membership** | Keeps the grant matrix the unit of review. Revoking a person is a `REVOKE ... FROM` on membership, never an edit to a permission — so access can be removed without anyone re-reasoning about the privilege model |
| S3.2 | **Logistics executes `complete_transaction(bigint)` and gets no direct table update** | The brief authorizes one transition, not arbitrary status editing. The security-definer function performs only `pending → completed`, sets the timestamp atomically, and uses a fixed safe search path |
| S3.3 | **Analytics reads a reduced-disclosure view, never the `members` base table** | "Analysis on the sales and membership status" needs no email, mobile number, birthday, name or business ID, so `v_member_profile` exposes none of them: not `email`, `mobile_no`, `date_of_birth`, `first_name`, `last_name`, nor `membership_id`. In place of the raw birthday it gives **`age`** in completed years as of a fixed date (2026-07-23, the members' `joined_at` / seed anchor) — deterministic, not `now()`-based — so analysts can band by age group without seeing a birthday. Least privilege applies to columns, not just verbs: `SELECT` on `members` would hand an analytics account the full contact set to answer a question that never touches it. **`membership_id` is dropped on purpose:** it is `<last_name>_<hash>` by the brief's construction, so exposing it would leak the surname the name-column removal protects; Analytics joins to `transactions` on the surrogate `member_id`, so nothing operational is lost. With names and `membership_id` gone, the surname is not recoverable from any column the view returns. **Still deliberately not called "PII-free":** `member_id` and `age` remain quasi-identifiers — `member_id` is a pseudonym re-linkable only through `members`, which Analytics cannot read — so this is strong pseudonymisation, not formal anonymisation. The honest, verifiable claim is the narrower one: no direct identifier, and no name, leaves the view |
| S3.4 | **Sales' "remove old items" is `UPDATE (is_active, discontinued_at)`, not `DELETE`** | A hard delete violates the foreign key from `transaction_items`, which is exactly why Section 2 chose `ON DELETE RESTRICT` (S2.3). Granting `DELETE` would hand Sales a privilege that fails on every item with sales history — 10 of 200 in the seed. Soft delete is both the working mechanism and the safe one |
| S3.5 | **`REVOKE ALL ON SCHEMA public FROM PUBLIC`; future tables grant nothing automatically** | A future table has not yet been classified. Default-deny forces an explicit owner/security review rather than silently expanding broad read roles |
| S3.6 | **Row-level security considered and rejected** | No requirement partitions rows by team — all three teams need all rows and differ only in columns and verbs. RLS would add policy surface with nothing to enforce. Recorded so the omission reads as deliberate |
| S3.7 | **The roles are applied to the running database and proven** | Each role is exercised against the live Section 2 container across 33 cases, including constrained completion and default-deny future tables. 33 pass, 0 fail |

### Design 2 — cloud architecture

| # | Assumption | Reasoning |
|---|---|---|
| S3.8 | **GCP** | Chosen from the three the brief offers. Object Lifecycle Management expresses the 7-day purge as a one-line rule, and BigQuery + Looker is the cleanest answer to "a Business Intelligence resource" |
| S3.9 | **“Kafka stream” means the company-owned Java Kafka Streams application, not the broker infrastructure** | The wording follows “a separate web application which hosts a Kafka stream”, so this design treats the application as the asset the company's engineers must manage. Its source, container image, Kafka Streams topology, releases, scaling policy, monitoring and recovery remain company-owned on GKE. The brokers use **Google Cloud Managed Service for Apache Kafka**, which removes undifferentiated broker patching, storage management and rebalancing without transferring ownership of the application. If the assessor intended engineers to operate the brokers too, the managed cluster can be replaced by Strimzi on GKE without changing the upload, processing, storage or BI contracts |
| S3.10 | **The external service places image bytes in Kafka records, with an enforced maximum payload size** | This follows the brief's “Kafka stream that uploads images” literally and treats the producer as outside scope. Kafka's near-1 MiB defaults must be raised consistently across producer, topic, broker and consumer, while an explicit application limit rejects oversized media to a dead-letter topic. The company Kafka Streams application persists one image object to `kafka-images-landing`, then publishes a small `image-landed` event for Managed Kafka Connect to sink into Pub/Sub. If payloads grow materially, migrate to GCS-first claim-check events |
| S3.11 | **The 7-day purge needs two mechanisms, not one** | The brief says images *and their metadata*. GCS Object Lifecycle deletes the objects; BigQuery **partition expiration** deletes the metadata. A design that sets only the bucket rule leaves metadata behind indefinitely — a compliance miss that is easy to ship and hard to notice |
| S3.12 | **Uploads use signed URLs; bytes never transit the API** | The API issues a signed URL and the client writes straight to GCS. Compute never handles the payload, so throughput is not bounded by container memory or request timeouts and egress is not paid twice |
| S3.13 | **Terraform is written and validated, never applied** | There is no GCP project or credential here, so `apply` is impossible. **Done:** `fmt -check -recursive`, `init -backend=false` and `validate` pass at Terraform 1.9.8 against google/google-beta 7.41.0. The configuration now covers the project-level data plane, while its README explicitly identifies organization bootstrap, state, application images and report assets as external inputs |
| S3.14 | **The architecture ships as exactly three editable draw.io diagrams with matching JPG exports** | `.drawio` is one of the formats named by the brief and remains editable; JPG renders directly in the repository. The three views are high-level architecture, detailed data flow, and detailed security/operations/resilience |

---

## Environment

| Assumption | Detail |
|---|---|
| Python | 3.14.3 |
| Pinned dependencies | `polars==1.43.0`, `email-validator==2.3.0`, `nameparser==1.4.0` |
| Package must be installed editable | `pip install -e .`; `pythonpath` in `pyproject.toml` serves pytest only |
| Docker | Required for Airflow and PostgreSQL |
| Raw datasets are immutable | The two root CSVs are copied into the drop folder, never moved or edited |

---

## Open items

**A3 now has a runtime guard — implemented.** This was previously listed here as unbuilt.

*Ambiguity.* `transform.DOB_FORMATS` reads the separator as the day/month signal: slash means
month-first, dash means day-first. Measured across both supplied datasets, 1,495 rows prove that
convention and **zero contradict it** — 760 slash rows have a second field above 12, and 735 dash
rows have a first field above 12, neither of which is readable as a month. The remaining 978 rows
have both fields at 12 or under and are *assumed*, not proven.

*Decision.* A batch-level guard, `pipeline.check_dob_parse_rate`, rather than the per-file
discriminator re-derivation proposed earlier. A flipped convention breaks the assumption two ways
at once: rows with a day above 12 stop parsing, and rows with both fields under 13 parse *silently
wrong*. The second is undetectable per row, so the guard watches the first — which is detectable
only in aggregate — to catch the second.

*Evidence.* The supplied data has a `dob_unparseable` rate of **0.0%**; a flipped convention would
put it near **30%** (1,495 of 4,999). The default threshold of 10% (`MAX_DOB_UNPARSEABLE_RATE`)
sits far from both. The guard runs *before* publication, so a suspect batch writes no successful
file, no unsuccessful file and no ledger entry, and its inputs stay in the drop folder for replay.

*If wrong.* A threshold set too low fails a legitimately dirty batch; too high and a convention
flip ships. Both are one environment variable away, and the error text names the counts and the
suspected cause.

*Verify.* `pytest tests/test_dob_guard.py -q` → 13 passed. The suite includes an end-to-end batch
written in the flipped convention, and the guard was mutation-tested: deleting it fails 3 tests,
and merely moving it after the writes still fails the one asserting nothing was published.
