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
| [S2](#section-2--proposed-not-yet-built) | Section 2 schema | **Proposed — awaiting your confirmation** |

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
| `literal` | ends exactly `@emailprovider.com` / `.net` | 0 | **0** |
| **`tld`** *(default)* | domain's TLD is `.com` or `.net` | 3,523 | **706** |
| `provider_allowlist` | domain is a real consumer provider | 0 | **0** |

**Evidence.** `emailprovider` is a placeholder, not a real domain. Zero of 4,999 addresses match it
literally. Reading it as "a genuine email provider" fails identically: the 3,351 distinct domains
are all generated surname domains (`smith.com`, `johnson.com`, `martinez.com`), with no gmail,
hotmail, yahoo, outlook, icloud, aol, proton, gmx, zoho or yandex among them. TLD distribution is
com 3,007 · net 516 · biz 502 · info 491 · org 483. Only the `tld` reading admits anyone, and it
preserves the brief's own `.com`/`.net` signal.

All three modes remain runnable so the rejected readings can be *reproduced* rather than taken on
trust. This is the single most consequential assumption in the submission.

**If wrong.** If the grader intended the literal string, the correct output is an empty successful
folder. Switching is one environment variable — no code change.

**Also rejected: MX / deliverability checking.** `email-validator` can verify a domain accepts
mail. I tested it and deliberately did not use it: 11 of 15 sampled domains have live MX records
(`miller.com` → Google, `brown.com` → Outlook, `smith.com` → none), because these are real
registered domains. The result is arbitrary, varies with live DNS, needs 3,351 lookups per batch,
and cannot be reproduced by a grader. Unacceptable in a deterministic batch pipeline.

**Verify.**
```bash
cd section1_data_pipeline
for p in tld literal provider_allowlist; do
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

**Decision.** Strip known honorific prefixes and suffixes, then take the first and last remaining
tokens.

- Prefixes: `Mr.` 43 · `Dr.` 27 · `Mrs.` 22 · `Miss` 6 · `Ms.` 6 — 104 total
- Suffixes: `MD` 42 · `DDS` 30 · `DVM` 19 · `PhD` 13 · `Jr.` 8 · `III` 3 · `II` 2 — 117 total

**Evidence.** This is validated, not assumed. After stripping, **all 4,999 names reduce to exactly
two tokens**, and the email local-part equals `First_Last` for **4,999 of 4,999** rows — an
independent field agreeing on every single record.

**Why it matters.** The membership ID is `<last_name>_<hash>`. Without suffix stripping, 117
applicants would be issued IDs beginning `MD_`, `DDS_` or `PhD_`.

**If wrong.** The honorific sets are a fixed list. A future name carrying an unlisted honorific
(`Prof.`, `Esq.`, `Sr.`) would keep it as a name token and mint a wrong ID. `Prof.`, `Rev.` and
`Sr.` are already included pre-emptively; anything beyond that is not detected.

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

**705 distinct IDs from 706 successful applications.** (Incidentally a nice cross-check on A3: a
`DD-MM-YYYY` row and a `YYYY/MM/DD` row resolve to the same date.)

**Consequence for Section 2.** `membership_id` cannot be a primary key. The schema uses a
surrogate `member_id` and treats `membership_id` as an indexed, non-unique business attribute.
Making it the PK fails on insert of the 706th row.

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

## Section 2 — proposed, not yet built

These follow from Section 1's findings and Section 3's requirements. **None is implemented; all
are open to your decision.** The ER diagram and full reasoning are in the design page shared
separately.

| # | Assumption | Forced by |
|---|---|---|
| S2.1 | Surrogate `member_id` primary key; `membership_id` is an indexed non-unique attribute | A6 — the ID collides |
| S2.2 | `transactions.status` enum exists | Section 3 grants Logistics `UPDATE` on it; without it there is nothing to grant |
| S2.3 | Items are soft-deleted (`is_active`), FK `ON DELETE RESTRICT` | Section 3 lets Sales "remove old items"; a hard delete orphans historical line items |
| S2.4 | Line items snapshot `unit_price` and `unit_weight_kg` at time of sale | `items.cost` is mutable; otherwise "top 10 members by spending" reprices history |
| S2.5 | Transaction totals are derived through a view, not stored | A stored total can drift from its own line items |
| S2.6 | `email` is unique on `members` | All 4,999 source emails are distinct |
| S2.7 | Money as `NUMERIC(12,2)` | **Awaiting your confirmation** |
| S2.8 | "Most frequently bought" means units sold | **Awaiting your confirmation** — ranks differently from orders-containing |
| S2.9 | Seed data is generated so the two analyst queries return rows | **Awaiting your confirmation** — the brief supplies no sales data |

---

## Environment

| Assumption | Detail |
|---|---|
| Python | 3.14.3 |
| Pinned dependencies | `polars==1.43.0`, `email-validator==2.3.0` |
| Package must be installed editable | `pip install -e .`; `pythonpath` in `pyproject.toml` serves pytest only |
| Docker | Required for Airflow and, later, PostgreSQL |
| Raw datasets are immutable | The two root CSVs are copied into the drop folder, never moved or edited |

---

## Open items

**A3 has no runtime guard.** The format-family convention is verified against the supplied data
but is not re-checked per batch. A future file that switched convention would be caught for the
~61% of rows carrying a day above 12, and would parse silently wrong for the rest.

The proposed fix is a batch-level assertion that re-derives the discriminator from each incoming
file — per family, that the month-position field never exceeds 12 and the day-position field
sometimes does — and fails the run on contradiction. This converts A3 from "true when I checked"
into "checked every hour". Not yet implemented.
