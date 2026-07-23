# Section 1 Membership Application Pipeline — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an hourly pipeline that ingests membership-application CSVs from a drop folder, cleans and validates them, mints membership IDs for successes, and consolidates results into `successful/` and `unsuccessful/` folders — orchestrated by Airflow in Docker.

**Architecture:** All pipeline logic lives in an importable `membership_pipeline` package with pure, individually testable functions; Airflow only orchestrates. Transforms run on every row before validation so rejected rows stay diagnosable. Outputs are buffered in memory and published by atomic rename; consumed inputs are archived as the final commit point.

**Tech Stack:** Python 3.14, polars 1.43.0, email-validator 2.3.0, pytest, Apache Airflow (Docker Compose).

## Global Constraints

- Working directory for all paths in this plan: `/home/xear/govtech_de_tha`
- All new code lives under `section1_data_pipeline/`
- The raw CSVs at the repo root (`applications_dataset_1.csv`, `applications_dataset_2.csv`) are **immutable** — copy them, never move or edit them
- Age cutoff: applicant must be born **on or before 2003-12-31** ("over 18 as of 1 Jan 2022")
- Membership ID format: `<last_name>_<sha256(YYYYMMDD).hexdigest()[:5]>`
- `EMAIL_DOMAIN_POLICY` default is `tld`; valid values are `tld`, `literal`, `provider_allowlist`
- Every CSV column is read as `String` — never let polars infer `mobile_no` as an integer
- End-to-end regression baseline: **4,999 input rows → 706 successful + 4,293 unsuccessful**
- Per-rule failure baseline: `mobile_not_8_digits` 3,758 · `not_above_18` 1,063 · `email_domain_not_allowed` 1,476 · `missing_name` 0 · `dob_unparseable` 0 · `email_invalid_format` 0
- **Commit granularity is a hard requirement.** Every commit must leave the test suite green and
  be revertible on its own. Never commit a failing test without its implementation. Where a task
  appends to an existing module twice, write-test-commit the first pass fully before starting the
  second, so each commit is a plain `git add <paths>` of a green tree.
- **No interactive git.** `git add -p`, `git add -i` and `git rebase -i` do not work in this
  environment. Split commits by ordering the work, never by interactive staging.
- **Test counts in "Expected:" lines are indicative, not binding.** The binding expectation is
  **zero failures** plus every newly named test present and passing. If a total differs from the
  plan's figure but nothing fails, that is fine — report the real number and continue. Do not
  invent tests or delete them to hit a number. The one figure that IS binding is the end-to-end
  baseline: 4,999 rows in → 706 successful + 4,293 unsuccessful.

## Commit Map

18 commits across 11 tasks. Each is independently testable and revertible.

| # | Task | Commit | Green after? |
|---|---|---|---|
| 1 | 1 | `chore(section1): scaffold package layout and pin dependencies` | no tests yet |
| 2 | 1 | `feat(section1): add pipeline configuration and business constants` | ✅ |
| 3 | 2 | `feat(section1): parse the four date-of-birth formats` | ✅ |
| 4 | 3 | `feat(section1): split name into first and last with honorific stripping` | ✅ |
| 5 | 4 | `feat(section1): normalise mobile numbers to digits only` | ✅ |
| 6 | 4 | `feat(section1): format birthdays and derive the above_18 flag` | ✅ |
| 7 | 5 | `feat(section1): mint membership IDs from surname and birthday hash` | ✅ |
| 8 | 6 | `feat(section1): validate email well-formedness via email-validator` | ✅ |
| 9 | 6 | `feat(section1): add the three configurable email domain policies` | ✅ |
| 10 | 7 | `feat(section1): accumulate per-row rejection reasons` | ✅ |
| 11 | 8 | `feat(section1): discover and read the hourly drop folder` | ✅ |
| 12 | 9 | `feat(section1): publish outputs atomically and archive consumed inputs` | ✅ |
| 13 | 9 | `feat(section1): orchestrate a batch end to end` | ✅ |
| 14 | 9 | `feat(section1): add the command-line entrypoint` | ✅ |
| 15 | 10 | `feat(section1): add the hourly Airflow DAG` | ✅ |
| 16 | 10 | `feat(section1): add the Dockerised Airflow stack` | ✅ |
| 17 | 11 | `chore(section1): add the processed application datasets` | ✅ |
| 18 | 11 | `docs(section1): document the pipeline and its judgment calls` | ✅ |

Commit 1 is the only one with no tests to run — it creates the package skeleton before any
behaviour exists. Every later commit must pass `./.venv/bin/pytest tests/ -q` before it is made.

---

## File Structure

```
section1_data_pipeline/
├── pyproject.toml                          # package metadata + pytest config
├── requirements.txt                        # pinned runtime deps
├── docker-compose.yaml                     # Airflow: postgres, init, webserver, scheduler
├── README.md                               # the brief's required markdown documentation
├── src/membership_pipeline/
│   ├── __init__.py
│   ├── __main__.py                         # CLI entrypoint
│   ├── config.py                           # Config dataclass, constants, env loading
│   ├── ingest.py                           # file discovery + typed CSV read
│   ├── transform.py                        # DOB parsing, name split, mobile, above_18
│   ├── membership.py                       # membership ID minting
│   ├── validate.py                         # 6 rules → rejection_reasons
│   └── pipeline.py                         # run_batch, atomic write, archive
├── dags/membership_applications_dag.py     # Airflow DAG (orchestration only)
├── tests/
│   ├── conftest.py                         # shared fixtures
│   ├── test_config.py
│   ├── test_transform.py
│   ├── test_membership.py
│   ├── test_validate.py
│   ├── test_ingest.py
│   └── test_pipeline.py                    # includes the 706/4293 end-to-end test
└── data/{incoming,archive,successful,unsuccessful}/
```

---

### Task 1: Project scaffold and configuration

**Files:**
- Create: `section1_data_pipeline/pyproject.toml`
- Create: `section1_data_pipeline/requirements.txt`
- Create: `section1_data_pipeline/src/membership_pipeline/__init__.py`
- Create: `section1_data_pipeline/src/membership_pipeline/config.py`
- Test: `section1_data_pipeline/tests/test_config.py`

**Interfaces:**
- Consumes: nothing
- Produces: `Config` frozen dataclass with fields `data_root: Path`, `email_domain_policy: str`; properties `incoming_dir`, `archive_dir`, `successful_dir`, `unsuccessful_dir` (all `Path`). Module constant `AGE_CUTOFF_DOB: datetime.date`, `HONORIFIC_PREFIXES: frozenset[str]`, `HONORIFIC_SUFFIXES: frozenset[str]`, `PROVIDER_ALLOWLIST: frozenset[str]`, `VALID_EMAIL_POLICIES: frozenset[str]`. Function `load_config(data_root: Path | None = None) -> Config`.

- [ ] **Step 1: Create the directory skeleton**

```bash
cd /home/xear/govtech_de_tha
mkdir -p section1_data_pipeline/src/membership_pipeline
mkdir -p section1_data_pipeline/tests
mkdir -p section1_data_pipeline/dags
mkdir -p section1_data_pipeline/data/{incoming,archive,successful,unsuccessful}
touch section1_data_pipeline/src/membership_pipeline/__init__.py
# keep the empty data dirs in git
for d in incoming archive successful unsuccessful; do
  touch "section1_data_pipeline/data/$d/.gitkeep"
done
```

- [ ] **Step 2: Write `requirements.txt`**

```
# Pinned — these exact versions were verified to install on Python 3.14.3.
polars==1.43.0
email-validator==2.3.0
pytest>=8,<9
```

- [ ] **Step 3: Write `pyproject.toml`**

```toml
[project]
name = "membership-pipeline"
version = "1.0.0"
description = "Hourly membership application processing pipeline"
requires-python = ">=3.11"
dependencies = ["polars==1.43.0", "email-validator==2.3.0"]

[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[tool.setuptools.packages.find]
where = ["src"]

[tool.pytest.ini_options]
pythonpath = ["src"]
testpaths = ["tests"]
```

- [ ] **Step 4: Create the virtualenv and install**

```bash
cd /home/xear/govtech_de_tha/section1_data_pipeline
python3 -m venv .venv
./.venv/bin/pip install --quiet --upgrade pip
./.venv/bin/pip install --quiet -r requirements.txt
./.venv/bin/python -c "import polars, email_validator; print(polars.__version__)"
```

Expected output: `1.43.0`

- [ ] **Step 5: Write the failing test**

Create `section1_data_pipeline/tests/test_config.py`:

```python
from datetime import date
from pathlib import Path

import pytest

from membership_pipeline.config import (
    AGE_CUTOFF_DOB,
    VALID_EMAIL_POLICIES,
    Config,
    load_config,
)


def test_age_cutoff_is_end_of_2003():
    """Over 18 as of 2022-01-01 means born on or before 2003-12-31."""
    assert AGE_CUTOFF_DOB == date(2003, 12, 31)


def test_default_email_policy_is_tld(monkeypatch, tmp_path):
    monkeypatch.delenv("EMAIL_DOMAIN_POLICY", raising=False)
    assert load_config(data_root=tmp_path).email_domain_policy == "tld"


def test_email_policy_read_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("EMAIL_DOMAIN_POLICY", "literal")
    assert load_config(data_root=tmp_path).email_domain_policy == "literal"


def test_unknown_email_policy_is_rejected(monkeypatch, tmp_path):
    monkeypatch.setenv("EMAIL_DOMAIN_POLICY", "wishful_thinking")
    with pytest.raises(ValueError, match="wishful_thinking"):
        load_config(data_root=tmp_path)


def test_all_policies_are_known():
    assert VALID_EMAIL_POLICIES == {"tld", "literal", "provider_allowlist"}


def test_config_exposes_the_four_data_directories(tmp_path):
    config = Config(data_root=tmp_path, email_domain_policy="tld")
    assert config.incoming_dir == tmp_path / "incoming"
    assert config.archive_dir == tmp_path / "archive"
    assert config.successful_dir == tmp_path / "successful"
    assert config.unsuccessful_dir == tmp_path / "unsuccessful"


def test_load_config_uses_package_data_root_by_default(monkeypatch):
    monkeypatch.delenv("PIPELINE_DATA_ROOT", raising=False)
    assert load_config().data_root.name == "data"


def test_data_root_read_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("PIPELINE_DATA_ROOT", str(tmp_path / "elsewhere"))
    assert load_config().data_root == Path(tmp_path / "elsewhere")
```

- [ ] **Step 6: Run the test to verify it fails**

```bash
cd /home/xear/govtech_de_tha/section1_data_pipeline
./.venv/bin/pytest tests/test_config.py -v
```

Expected: collection error — `ModuleNotFoundError: No module named 'membership_pipeline.config'`

- [ ] **Step 7: Write `src/membership_pipeline/config.py`**

```python
"""Configuration and business constants for the membership pipeline."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

# "Over 18 as of 1 Jan 2022": someone born 2004-01-01 turns exactly 18 that day,
# which is not *over* 18, so the last qualifying birth date is 2003-12-31.
AGE_CUTOFF_DOB = date(2003, 12, 31)

HONORIFIC_PREFIXES = frozenset({"mr.", "mrs.", "ms.", "miss", "dr.", "prof.", "rev."})
HONORIFIC_SUFFIXES = frozenset({"md", "dds", "dvm", "phd", "jr.", "sr.", "ii", "iii", "iv"})

# The brief's literal wording. Retained so the `literal` policy is runnable and its
# result (zero successful applications) is reproducible rather than merely asserted.
LITERAL_EMAIL_DOMAINS = ("emailprovider.com", "emailprovider.net")

ALLOWED_TLDS = ("com", "net")

PROVIDER_ALLOWLIST = frozenset({
    "gmail.com", "googlemail.com", "hotmail.com", "outlook.com", "live.com",
    "msn.com", "yahoo.com", "ymail.com", "icloud.com", "me.com", "aol.com",
    "protonmail.com", "proton.me", "gmx.com", "zoho.com", "yandex.com", "mail.com",
})

VALID_EMAIL_POLICIES = frozenset({"tld", "literal", "provider_allowlist"})

DEFAULT_DATA_ROOT = Path(__file__).resolve().parents[2] / "data"


@dataclass(frozen=True)
class Config:
    data_root: Path
    email_domain_policy: str

    @property
    def incoming_dir(self) -> Path:
        return self.data_root / "incoming"

    @property
    def archive_dir(self) -> Path:
        return self.data_root / "archive"

    @property
    def successful_dir(self) -> Path:
        return self.data_root / "successful"

    @property
    def unsuccessful_dir(self) -> Path:
        return self.data_root / "unsuccessful"


def load_config(data_root: Path | None = None) -> Config:
    policy = os.environ.get("EMAIL_DOMAIN_POLICY", "tld")
    if policy not in VALID_EMAIL_POLICIES:
        raise ValueError(
            f"Unknown EMAIL_DOMAIN_POLICY {policy!r}; "
            f"expected one of {sorted(VALID_EMAIL_POLICIES)}"
        )

    if data_root is None:
        env_root = os.environ.get("PIPELINE_DATA_ROOT")
        data_root = Path(env_root) if env_root else DEFAULT_DATA_ROOT

    return Config(data_root=data_root, email_domain_policy=policy)
```

- [ ] **Step 8: Run the test to verify it passes**

```bash
./.venv/bin/pytest tests/test_config.py -v
```

Expected: `8 passed`

- [ ] **Step 9: Add a `.gitignore` for the venv**

Create `section1_data_pipeline/.gitignore`:

```
.venv/
logs/
__pycache__/
*.pyc
.pytest_cache/
*.egg-info/
```

- [ ] **Step 10: Commit 1 — the scaffold**

Stage only the skeleton. `config.py` and its test are deliberately excluded so this
commit is a pure structural change that can be reverted without touching behaviour.

```bash
cd /home/xear/govtech_de_tha
git add section1_data_pipeline/.gitignore \
        section1_data_pipeline/pyproject.toml \
        section1_data_pipeline/requirements.txt \
        section1_data_pipeline/src/membership_pipeline/__init__.py \
        section1_data_pipeline/data
git commit -m "chore(section1): scaffold package layout and pin dependencies

Creates the membership_pipeline src layout, the four data directories the hourly
pipeline reads and writes, and pins polars 1.43.0 and email-validator 2.3.0 --
both verified to install on Python 3.14.3.

No behaviour yet, so there are no tests to run at this commit."
```

Verify nothing unwanted was staged:

```bash
git show --stat HEAD
```

Expected: no `.venv/`, no `__pycache__/`, no `config.py`.

- [ ] **Step 11: Commit 2 — the configuration module**

```bash
cd /home/xear/govtech_de_tha
git add section1_data_pipeline/src/membership_pipeline/config.py \
        section1_data_pipeline/tests/test_config.py
git commit -m "feat(section1): add pipeline configuration and business constants

Holds the decisions that the rest of the pipeline reads rather than re-deriving:
the 2003-12-31 age cutoff for 'over 18 as of 1 Jan 2022', the honorific prefix
and suffix sets used when splitting names, and the three selectable email domain
policies with 'tld' as the default.

An unknown EMAIL_DOMAIN_POLICY fails loudly at load time rather than silently
falling back, so a typo cannot quietly change which applicants are accepted."
```

---

### Task 2: Date-of-birth parsing

**Files:**
- Create: `section1_data_pipeline/src/membership_pipeline/transform.py`
- Test: `section1_data_pipeline/tests/test_transform.py`

**Interfaces:**
- Consumes: nothing from earlier tasks
- Produces: `parse_dob_expr() -> pl.Expr` returning a `pl.Date` expression (null when unparseable), reading the `date_of_birth` column.

**Background the implementer needs:** the source data uses four date formats. The **separator decides the day/month order** — slash-with-year-last is month-first (`MM/DD/YYYY`), dash-with-year-last is day-first (`DD-MM-YYYY`). 978 rows are individually ambiguous (both leading fields ≤ 12) and can only be resolved by this rule, so never add a permissive fallback parser.

- [ ] **Step 1: Write the failing test**

Create `section1_data_pipeline/tests/test_transform.py`:

```python
from datetime import date

import polars as pl
import pytest

from membership_pipeline.transform import parse_dob_expr


def parse_one(raw: str):
    """Run the expression over a single value and return the parsed date."""
    df = pl.DataFrame({"date_of_birth": [raw]}, schema={"date_of_birth": pl.String})
    return df.select(parse_dob_expr().alias("dob")).item()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1986-01-10", date(1986, 1, 10)),   # YYYY-MM-DD
        ("1986/01/10", date(1986, 1, 10)),   # YYYY/MM/DD
        ("07/03/2016", date(2016, 7, 3)),    # MM/DD/YYYY -> 3 July
        ("14-03-1973", date(1973, 3, 14)),   # DD-MM-YYYY -> 14 March
    ],
)
def test_each_known_format_parses(raw, expected):
    assert parse_one(raw) == expected


def test_separator_disambiguates_when_both_fields_are_under_13():
    """03/04/2005 and 03-04-2005 are the same digits but different dates."""
    assert parse_one("03/04/2005") == date(2005, 3, 4)   # slash -> month first
    assert parse_one("03-04-2005") == date(2005, 4, 3)   # dash  -> day first


def test_surrounding_whitespace_is_tolerated():
    assert parse_one("  1986-01-10  ") == date(1986, 1, 10)


@pytest.mark.parametrize(
    "raw",
    ["", "not-a-date", "1986-13-01", "31-02-1990", "10/31/199", "19860110"],
)
def test_unparseable_values_return_null(raw):
    assert parse_one(raw) is None
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd /home/xear/govtech_de_tha/section1_data_pipeline
./.venv/bin/pytest tests/test_transform.py -v
```

Expected: `ModuleNotFoundError: No module named 'membership_pipeline.transform'`

- [ ] **Step 3: Write `src/membership_pipeline/transform.py`**

```python
"""Row-level cleaning and derivation of the membership application fields."""

from __future__ import annotations

import polars as pl

# The separator carries the day/month convention in this feed: slash-with-year-last
# is month-first, dash-with-year-last is day-first. 978 rows have both leading fields
# <= 12 and are only resolvable by this rule, so the patterns are matched strictly and
# anything unrecognised becomes null rather than being guessed at.
DOB_FORMATS: tuple[tuple[str, str], ...] = (
    (r"^\d{4}-\d{2}-\d{2}$", "%Y-%m-%d"),
    (r"^\d{4}/\d{2}/\d{2}$", "%Y/%m/%d"),
    (r"^\d{2}/\d{2}/\d{4}$", "%m/%d/%Y"),
    (r"^\d{2}-\d{2}-\d{4}$", "%d-%m-%Y"),
)


def parse_dob_expr() -> pl.Expr:
    """Parse `date_of_birth` into a Date, yielding null for unrecognised values."""
    raw = pl.col("date_of_birth").str.strip_chars()

    expr = pl.when(raw.str.contains(DOB_FORMATS[0][0])).then(
        raw.str.to_date(DOB_FORMATS[0][1], strict=False)
    )
    for pattern, fmt in DOB_FORMATS[1:]:
        expr = expr.when(raw.str.contains(pattern)).then(
            raw.str.to_date(fmt, strict=False)
        )
    return expr.otherwise(None)
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
./.venv/bin/pytest tests/test_transform.py -v
```

Expected: `12 passed`

If `31-02-1990` does not return null, `strict=False` is not suppressing the invalid-calendar-date error as expected — check the polars version is 1.43.0 before changing the implementation.

- [ ] **Step 5: Commit**

```bash
cd /home/xear/govtech_de_tha
git add section1_data_pipeline/
git commit -m "feat(section1): parse the four date-of-birth formats

The feed mixes YYYY-MM-DD, YYYY/MM/DD, MM/DD/YYYY and DD-MM-YYYY. The separator
decides day/month order for the year-last formats, which is the only thing that
disambiguates the 978 rows where both leading fields are 12 or under.

Unrecognised values become null rather than falling back to a permissive parser,
because a silently mis-parsed birthday corrupts both above_18 and the membership ID."
```

---

### Task 3: Name splitting with honorific stripping

**Files:**
- Modify: `section1_data_pipeline/src/membership_pipeline/transform.py`
- Modify: `section1_data_pipeline/tests/test_transform.py`

**Interfaces:**
- Consumes: `HONORIFIC_PREFIXES`, `HONORIFIC_SUFFIXES` from `membership_pipeline.config`
- Produces: `core_name_expr() -> pl.Expr` (String), `first_name_expr() -> pl.Expr` (String), `last_name_expr() -> pl.Expr` (String)

**Background:** honorifics must be stripped before splitting because the membership ID is derived from `last_name`. This is verified against the source data — after stripping, all 4,999 names reduce to exactly two tokens and match their email local-part.

- [ ] **Step 1: Write the failing test (append to `tests/test_transform.py`)**

```python
from membership_pipeline.transform import (
    core_name_expr,
    first_name_expr,
    last_name_expr,
)


def split_one(raw: str) -> tuple[str, str]:
    df = pl.DataFrame({"name": [raw]}, schema={"name": pl.String})
    row = df.select(
        first_name_expr().alias("first"), last_name_expr().alias("last")
    ).row(0)
    return row


def core_one(raw: str) -> str:
    df = pl.DataFrame({"name": [raw]}, schema={"name": pl.String})
    return df.select(core_name_expr().alias("core")).item()


def test_plain_two_token_name():
    assert split_one("William Dixon") == ("William", "Dixon")


@pytest.mark.parametrize(
    "prefix", ["Mr.", "Mrs.", "Ms.", "Miss", "Dr."]
)
def test_prefixes_are_stripped(prefix):
    assert split_one(f"{prefix} Scott Martinez") == ("Scott", "Martinez")


@pytest.mark.parametrize(
    "suffix", ["MD", "DDS", "DVM", "PhD", "Jr.", "Sr.", "II", "III", "IV"]
)
def test_suffixes_are_stripped(suffix):
    assert split_one(f"Arthur Hall {suffix}") == ("Arthur", "Hall")


def test_prefix_and_suffix_together():
    assert core_one("Mr. Larry Grimes MD") == "Larry Grimes"
    assert split_one("Mr. Larry Grimes MD") == ("Larry", "Grimes")


def test_stripping_is_case_insensitive():
    assert split_one("DR. samuel THOMPSON phd") == ("samuel", "THOMPSON")


def test_ordinary_name_that_looks_like_a_suffix_is_not_over_stripped():
    """'Ivy' starts with the letters of 'IV' but is a real name token."""
    assert split_one("Ivy Nelson") == ("Ivy", "Nelson")


def test_surrounding_and_repeated_whitespace_is_normalised():
    assert split_one("  Kristen   Horn  ") == ("Kristen", "Horn")


def test_empty_name_yields_empty_parts():
    assert split_one("   ") == ("", "")
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
./.venv/bin/pytest tests/test_transform.py -v
```

Expected: `ImportError: cannot import name 'core_name_expr'`

- [ ] **Step 3: Add the name expressions to `transform.py`**

Add these imports at the top of `transform.py`:

```python
from membership_pipeline.config import HONORIFIC_PREFIXES, HONORIFIC_SUFFIXES
```

Append to `transform.py`:

```python
def _alternation(tokens: frozenset[str]) -> str:
    """Build a regex alternation from literal tokens, longest first.

    Longest-first matters so that `III` is tried before `II`; otherwise the
    shorter alternative wins and leaves a stray `I` behind.
    """
    escaped = (token.replace(".", r"\.") for token in tokens)
    return "|".join(sorted(escaped, key=len, reverse=True))


# `(?i)` is an inline case-insensitivity flag. Anchoring to a word boundary plus
# whitespace prevents a real name token from being eaten -- "Ivy Nelson" keeps
# "Ivy" because the suffix pattern requires the token to stand alone at the end.
PREFIX_PATTERN = rf"(?i)^({_alternation(HONORIFIC_PREFIXES)})\s+"
SUFFIX_PATTERN = rf"(?i)\s+({_alternation(HONORIFIC_SUFFIXES)})$"


def core_name_expr() -> pl.Expr:
    """The applicant's name with honorific prefixes and suffixes removed."""
    return (
        pl.col("name")
        .str.strip_chars()
        .str.replace_all(r"\s+", " ")
        .str.replace(PREFIX_PATTERN, "")
        .str.replace(SUFFIX_PATTERN, "")
        .str.strip_chars()
    )


def first_name_expr() -> pl.Expr:
    return core_name_expr().str.split(" ").list.first().fill_null("")


def last_name_expr() -> pl.Expr:
    return core_name_expr().str.split(" ").list.last().fill_null("")
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
./.venv/bin/pytest tests/test_transform.py -v
```

Expected: `29 passed`

- [ ] **Step 5: Verify against the real data — every name must reduce to two tokens**

```bash
cd /home/xear/govtech_de_tha
./section1_data_pipeline/.venv/bin/python - <<'PY'
import polars as pl, sys
sys.path.insert(0, "section1_data_pipeline/src")
from membership_pipeline.transform import core_name_expr

df = pl.concat([
    pl.read_csv(f, infer_schema_length=0)
    for f in ("applications_dataset_1.csv", "applications_dataset_2.csv")
])
tokens = df.select(core_name_expr().str.split(" ").list.len().alias("n"))
print(tokens["n"].value_counts().sort("n"))
PY
```

Expected: a single row — `n=2, count=4999`. Any other token count means the honorific sets are incomplete.

- [ ] **Step 6: Commit**

```bash
cd /home/xear/govtech_de_tha
git add section1_data_pipeline/
git commit -m "feat(section1): split name into first and last with honorific stripping

Prefixes (Mr./Mrs./Ms./Miss/Dr.) and suffixes (MD/DDS/DVM/PhD/Jr./Sr./II/III/IV)
are removed before splitting, because the membership ID is derived from last_name
and would otherwise be minted from 'MD' for 104 applicants.

Alternations are built longest-first so III is matched before II. Verified against
the source data: all 4,999 names reduce to exactly two tokens after stripping."
```

---

### Task 4: Mobile normalisation and the above_18 flag

**Files:**
- Modify: `section1_data_pipeline/src/membership_pipeline/transform.py`
- Modify: `section1_data_pipeline/tests/test_transform.py`

**Interfaces:**
- Consumes: `parse_dob_expr()` from Task 2, `AGE_CUTOFF_DOB` from config
- Produces: `normalised_mobile_expr() -> pl.Expr` (String), `above_18_expr() -> pl.Expr` (Boolean), `formatted_dob_expr() -> pl.Expr` (String, `YYYYMMDD`, null when unparseable), `add_derived_columns(df: pl.DataFrame) -> pl.DataFrame`

**Background:** 304 mobile numbers contain a space (`6655 1251`). Stripping non-digits before the 8-digit test is what takes the passing count from 937 to 1,241.

**Commit boundary:** this task produces **two** commits. Complete Steps 1–5 (mobile) entirely,
including the commit, before starting Step 6. Do not write the Step 6 tests early — the tree must
be green at commit 5.

#### Pass A — mobile normalisation (commit 5)

- [ ] **Step 1: Write the failing test (append to `tests/test_transform.py`)**

```python
from membership_pipeline.transform import normalised_mobile_expr


def mobile_one(raw: str) -> str:
    df = pl.DataFrame({"mobile_no": [raw]}, schema={"mobile_no": pl.String})
    return df.select(normalised_mobile_expr().alias("m")).item()


def test_spaces_are_stripped_from_mobile():
    assert mobile_one("6655 1251") == "66551251"


def test_digits_only_mobile_is_unchanged():
    assert mobile_one("40601711") == "40601711"


def test_mobile_leading_zeros_are_preserved():
    """A string column, not an integer -- 0 must survive."""
    assert mobile_one("06551251") == "06551251"


def test_assorted_punctuation_is_stripped_from_mobile():
    assert mobile_one("+65 6655-1251") == "6566551251"
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
./.venv/bin/pytest tests/test_transform.py -v
```

Expected: `ImportError: cannot import name 'normalised_mobile_expr'`

- [ ] **Step 3: Append `normalised_mobile_expr` to `transform.py`**

```python
def normalised_mobile_expr() -> pl.Expr:
    """Digits only. 304 source values contain a space, which would otherwise
    fail the 8-digit check despite being valid 8-digit numbers."""
    return pl.col("mobile_no").str.replace_all(r"\D", "")
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
./.venv/bin/pytest tests/ -q
```

Expected: zero failures, including the four new mobile tests.

- [ ] **Step 5: Commit 5 — mobile normalisation**

```bash
cd /home/xear/govtech_de_tha
git add section1_data_pipeline/src/membership_pipeline/transform.py \
        section1_data_pipeline/tests/test_transform.py
git commit -m "feat(section1): normalise mobile numbers to digits only

Reduces mobile_no to digits before any length check. 304 source values contain a
space, so skipping this step drops the count of valid 8-digit numbers from 1,241
to 937 -- silently rejecting applicants who supplied a perfectly good number."
```

#### Pass B — birthday formatting and above_18 (commit 6)

- [ ] **Step 6: Write the failing test (append to `tests/test_transform.py`)**

```python
from membership_pipeline.transform import (
    above_18_expr,
    add_derived_columns,
    formatted_dob_expr,
)


def above_18_one(raw: str) -> bool:
    df = pl.DataFrame({"date_of_birth": [raw]}, schema={"date_of_birth": pl.String})
    return df.select(above_18_expr().alias("a")).item()


def test_formatted_dob_is_yyyymmdd():
    df = pl.DataFrame({"date_of_birth": ["14-03-1973"]}, schema={"date_of_birth": pl.String})
    assert df.select(formatted_dob_expr().alias("d")).item() == "19730314"


def test_formatted_dob_is_null_when_unparseable():
    df = pl.DataFrame({"date_of_birth": ["garbage"]}, schema={"date_of_birth": pl.String})
    assert df.select(formatted_dob_expr().alias("d")).item() is None


def test_above_18_boundary_is_end_of_2003():
    assert above_18_one("2003-12-31") is True    # last qualifying day
    assert above_18_one("2004-01-01") is False   # turns exactly 18 on 2022-01-01
    assert above_18_one("1950-01-07") is True
    assert above_18_one("2018-12-25") is False


def test_above_18_is_false_when_dob_unparseable():
    assert above_18_one("garbage") is False


def test_add_derived_columns_produces_the_full_schema():
    df = pl.DataFrame(
        {
            "name": ["Mr. Larry Grimes MD"],
            "email": ["Larry_Grimes@example.com"],
            "date_of_birth": ["14-03-1973"],
            "mobile_no": ["6655 1251"],
        },
        schema={c: pl.String for c in ("name", "email", "date_of_birth", "mobile_no")},
    )
    out = add_derived_columns(df)
    assert out["first_name"][0] == "Larry"
    assert out["last_name"][0] == "Grimes"
    assert out["date_of_birth"][0] == "19730314"
    assert out["mobile_no"][0] == "66551251"
    assert out["above_18"][0] is True
    assert out["dob_parsed"].dtype == pl.Date
```

- [ ] **Step 7: Run the test to verify it fails**

```bash
./.venv/bin/pytest tests/test_transform.py -v
```

Expected: `ImportError: cannot import name 'above_18_expr'`

- [ ] **Step 8: Append the remaining expressions to `transform.py`**

Extend the config import at the top to include the age cutoff:

```python
from membership_pipeline.config import (
    AGE_CUTOFF_DOB,
    HONORIFIC_PREFIXES,
    HONORIFIC_SUFFIXES,
)
```

Append:

```python
def formatted_dob_expr() -> pl.Expr:
    """Birth date rendered as YYYYMMDD; null when the source was unparseable."""
    return parse_dob_expr().dt.strftime("%Y%m%d")


def above_18_expr() -> pl.Expr:
    """True when the applicant was over 18 on 1 Jan 2022.

    An unparseable birthday cannot be shown to be over 18, so it is False rather
    than null -- the row is separately rejected as `dob_unparseable`.
    """
    return (parse_dob_expr() <= pl.lit(AGE_CUTOFF_DOB)).fill_null(False)


def add_derived_columns(df: pl.DataFrame) -> pl.DataFrame:
    """Apply every cleaning and derivation step to a raw application frame.

    Runs on all rows, including ones that will be rejected, so that the
    unsuccessful output stays diagnosable for downstream engineers.
    """
    return df.with_columns(
        first_name_expr().alias("first_name"),
        last_name_expr().alias("last_name"),
        parse_dob_expr().alias("dob_parsed"),
        formatted_dob_expr().alias("date_of_birth"),
        normalised_mobile_expr().alias("mobile_no"),
        above_18_expr().alias("above_18"),
    )
```

- [ ] **Step 9: Run the test to verify it passes**

```bash
./.venv/bin/pytest tests/ -q
```

Expected: zero failures, including the five new formatting and above_18 tests.

- [ ] **Step 10: Commit 6 — birthday formatting and the above_18 flag**

```bash
cd /home/xear/govtech_de_tha
git add section1_data_pipeline/
git commit -m "feat(section1): format birthdays and derive the above_18 flag

Renders parsed birthdays as YYYYMMDD, which is both the brief's required output
format and the input to the membership ID hash.

above_18 uses the 2003-12-31 cutoff and is False rather than null for unparseable
birthdays: an unknown birthday cannot be shown to be over 18, and the row is
separately rejected by its own dob_unparseable rule.

add_derived_columns applies every transformation to all rows, including ones that
will be rejected, so the unsuccessful output stays diagnosable."
```

---

### Task 5: Membership ID minting

**Files:**
- Create: `section1_data_pipeline/src/membership_pipeline/membership.py`
- Test: `section1_data_pipeline/tests/test_membership.py`

**Interfaces:**
- Consumes: nothing
- Produces: `membership_id(last_name: str, dob_yyyymmdd: str) -> str`, `membership_id_expr() -> pl.Expr` (String) reading columns `last_name` and `date_of_birth`

**Background:** the ID is **not unique**. `Kenneth Williamson` and `Bethany Williamson` share both surname and birthday (1954-03-10) and mint the same ID. The pipeline emits it as specified and does not deduplicate — a test pins this behaviour so it isn't "fixed" by accident.

- [ ] **Step 1: Write the failing test**

Create `section1_data_pipeline/tests/test_membership.py`:

```python
import hashlib

import polars as pl

from membership_pipeline.membership import membership_id, membership_id_expr


def test_id_is_last_name_underscore_five_hex_chars():
    assert membership_id("Williamson", "19540310") == "Williamson_2b72a"


def test_hash_matches_sha256_of_the_formatted_birthday():
    expected = hashlib.sha256(b"19540310").hexdigest()[:5]
    assert expected == "2b72a"
    assert membership_id("Anyone", "19540310").endswith(expected)


def test_hash_is_exactly_five_characters():
    _, _, digest = membership_id("Horn", "19740910").partition("_")
    assert len(digest) == 5


def test_different_birthdays_give_different_hashes():
    assert membership_id("Horn", "19740910") != membership_id("Horn", "19740911")


def test_id_collides_for_same_surname_and_birthday():
    """Documented behaviour: membership IDs are not unique.

    Kenneth Williamson and Bethany Williamson both mint Williamson_2b72a.
    Section 2 must therefore use a surrogate primary key.
    """
    assert membership_id("Williamson", "19540310") == membership_id("Williamson", "19540310")


def test_expression_matches_the_scalar_function():
    df = pl.DataFrame(
        {"last_name": ["Williamson", "Horn"], "date_of_birth": ["19540310", "19740910"]},
        schema={"last_name": pl.String, "date_of_birth": pl.String},
    )
    got = df.select(membership_id_expr().alias("id"))["id"].to_list()
    assert got == ["Williamson_2b72a", membership_id("Horn", "19740910")]
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
./.venv/bin/pytest tests/test_membership.py -v
```

Expected: `ModuleNotFoundError: No module named 'membership_pipeline.membership'`

- [ ] **Step 3: Write `src/membership_pipeline/membership.py`**

```python
"""Membership ID minting for successful applications."""

from __future__ import annotations

import hashlib

import polars as pl

HASH_LENGTH = 5


def membership_id(last_name: str, dob_yyyymmdd: str) -> str:
    """`<last_name>_<sha256(YYYYMMDD)[:5]>` as specified by the brief.

    Not unique: applicants sharing a surname and a birthday mint the same ID.
    """
    digest = hashlib.sha256(dob_yyyymmdd.encode("utf-8")).hexdigest()[:HASH_LENGTH]
    return f"{last_name}_{digest}"


def membership_id_expr() -> pl.Expr:
    """Vectorised form of `membership_id` over `last_name` and `date_of_birth`."""
    return pl.struct("last_name", "date_of_birth").map_elements(
        lambda row: membership_id(row["last_name"], row["date_of_birth"]),
        return_dtype=pl.String,
    )
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
./.venv/bin/pytest tests/test_membership.py -v
```

Expected: `6 passed`

- [ ] **Step 5: Commit**

```bash
cd /home/xear/govtech_de_tha
git add section1_data_pipeline/
git commit -m "feat(section1): mint membership IDs from surname and birthday hash

Implements <last_name>_<sha256(YYYYMMDD)[:5]> as specified.

A test pins the fact that these IDs are not unique: Kenneth and Bethany
Williamson share a surname and a 1954-03-10 birthday, so both mint
Williamson_2b72a. Section 2 must use a surrogate primary key."
```

---

### Task 6: Email validation and the three domain policies

**Files:**
- Create: `section1_data_pipeline/src/membership_pipeline/validate.py`
- Test: `section1_data_pipeline/tests/test_validate.py`

**Interfaces:**
- Consumes: `Config`, `ALLOWED_TLDS`, `LITERAL_EMAIL_DOMAINS`, `PROVIDER_ALLOWLIST` from config
- Produces: `is_rfc_valid_email(address: str) -> bool`, `rfc_valid_email_expr() -> pl.Expr` (Boolean), `domain_allowed_expr(policy: str) -> pl.Expr` (Boolean)

**Background:** the brief's literal rule matches zero rows, so the rule is split into RFC well-formedness (delegated to `email-validator`) and a configurable domain policy. Never enable `check_deliverability` — it issues live DNS lookups and makes results irreproducible.

- [ ] **Step 1: Write the failing test**

Create `section1_data_pipeline/tests/test_validate.py`:

```python
import polars as pl
import pytest

from membership_pipeline.validate import (
    domain_allowed_expr,
    is_rfc_valid_email,
    rfc_valid_email_expr,
)


def allowed(address: str, policy: str) -> bool:
    df = pl.DataFrame({"email": [address]}, schema={"email": pl.String})
    return df.select(domain_allowed_expr(policy).alias("ok")).item()


@pytest.mark.parametrize(
    "address",
    ["Kristen_Horn@lin.com", "a.b+tag@sub.example.net", "x@y.co"],
)
def test_well_formed_addresses_pass_rfc_check(address):
    assert is_rfc_valid_email(address) is True


@pytest.mark.parametrize(
    "address",
    ["", "no-at-sign", "two@@ats.com", "trailing@", "@leading.com", "spaces in@x.com"],
)
def test_malformed_addresses_fail_rfc_check(address):
    assert is_rfc_valid_email(address) is False


def test_rfc_expression_matches_the_scalar_function():
    df = pl.DataFrame({"email": ["a@b.com", "broken"]}, schema={"email": pl.String})
    assert df.select(rfc_valid_email_expr().alias("ok"))["ok"].to_list() == [True, False]


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("Kristen_Horn@lin.com", True),
        ("Tony_Shepherd@petersen.com", True),
        ("someone@example.net", True),
        ("William_Dixon@woodward-fuller.biz", False),
        ("Sandra_Williamson@dixon.info", False),
        ("someone@example.org", False),
    ],
)
def test_tld_policy_accepts_only_com_and_net(address, expected):
    assert allowed(address, "tld") is expected


def test_tld_policy_is_case_insensitive():
    assert allowed("SOMEONE@EXAMPLE.COM", "tld") is True


def test_tld_policy_is_not_fooled_by_com_inside_the_domain():
    assert allowed("someone@com.example.org", "tld") is False


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("someone@emailprovider.com", True),
        ("someone@emailprovider.net", True),
        ("someone@lin.com", False),
        ("someone@notemailprovider.com", False),
    ],
)
def test_literal_policy_matches_the_briefs_wording(address, expected):
    assert allowed(address, "literal") is expected


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("someone@gmail.com", True),
        ("someone@hotmail.com", True),
        ("someone@lin.com", False),
        ("someone@smith.com", False),
    ],
)
def test_provider_allowlist_policy(address, expected):
    assert allowed(address, "provider_allowlist") is expected


def test_unknown_policy_raises():
    with pytest.raises(ValueError, match="daydreaming"):
        domain_allowed_expr("daydreaming")
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
./.venv/bin/pytest tests/test_validate.py -v
```

Expected: `ModuleNotFoundError: No module named 'membership_pipeline.validate'`

- [ ] **Step 3: Write `src/membership_pipeline/validate.py`**

```python
"""Validity checks that decide whether an application succeeds."""

from __future__ import annotations

import polars as pl
from email_validator import EmailNotValidError, validate_email

from membership_pipeline.config import (
    ALLOWED_TLDS,
    LITERAL_EMAIL_DOMAINS,
    PROVIDER_ALLOWLIST,
    VALID_EMAIL_POLICIES,
)


def is_rfc_valid_email(address: str) -> bool:
    """RFC 5322 / IDNA well-formedness.

    `check_deliverability` stays off deliberately: it performs live DNS MX lookups,
    which would make the pipeline's output depend on network state and vary between
    runs. Domain acceptability is a separate, configurable policy.
    """
    try:
        validate_email(address, check_deliverability=False)
    except (EmailNotValidError, ValueError):
        return False
    return True


def rfc_valid_email_expr() -> pl.Expr:
    return (
        pl.col("email")
        .fill_null("")
        .map_elements(is_rfc_valid_email, return_dtype=pl.Boolean)
    )


def domain_allowed_expr(policy: str) -> pl.Expr:
    """Whether the address's domain satisfies the configured policy."""
    if policy not in VALID_EMAIL_POLICIES:
        raise ValueError(
            f"Unknown email domain policy {policy!r}; "
            f"expected one of {sorted(VALID_EMAIL_POLICIES)}"
        )

    address = pl.col("email").fill_null("").str.strip_chars().str.to_lowercase()

    if policy == "literal":
        # The brief's exact wording. Matches nothing in the supplied data.
        return pl.any_horizontal(
            *[address.str.ends_with(f"@{domain}") for domain in LITERAL_EMAIL_DOMAINS]
        )

    # Everything after the final '@' is the domain.
    domain = address.str.split("@").list.last()

    if policy == "provider_allowlist":
        return domain.is_in(list(PROVIDER_ALLOWLIST))

    return pl.any_horizontal(
        *[domain.str.ends_with(f".{tld}") for tld in ALLOWED_TLDS]
    )
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
./.venv/bin/pytest tests/test_validate.py -v
```

Expected: `27 passed`

- [ ] **Step 5: Commit 8 — RFC well-formedness**

**Do this task in two passes**, so each commit is a plain `git add` of a green tree. Steps 1–4
above give the complete code; split it as follows and complete pass A fully before starting B.

| | Pass A (commit 8) | Pass B (commit 9) |
|---|---|---|
| `validate.py` | imports, `is_rfc_valid_email`, `rfc_valid_email_expr` | `domain_allowed_expr` |
| `test_validate.py` | `test_well_formed_addresses_pass_rfc_check`, `test_malformed_addresses_fail_rfc_check`, `test_rfc_expression_matches_the_scalar_function` | the `allowed` helper and every `*_policy*` test |

Pass A must be green on its own — write only the pass-A imports from `config` that it actually
uses, and add the rest in pass B.

```bash
cd /home/xear/govtech_de_tha
./section1_data_pipeline/.venv/bin/pytest section1_data_pipeline/tests/ -q
git add section1_data_pipeline/src/membership_pipeline/validate.py \
        section1_data_pipeline/tests/test_validate.py
git commit -m "feat(section1): validate email well-formedness via email-validator

Delegates RFC 5322 and IDNA checking to email-validator rather than a hand-rolled
regex. All 4,999 supplied addresses pass, so this does not discriminate on its
own -- but it is the correct tool and guards against malformed future input.

check_deliverability stays off deliberately: live MX lookups would make the
pipeline's output depend on network state and vary between runs. 11 of 15 sampled
source domains resolve, so enabling it would produce an arbitrary, irreproducible
result rather than a meaningful one."
```

Confirm the suite is still green at this commit:

```bash
cd section1_data_pipeline && ./.venv/bin/pytest tests/ -q
```

- [ ] **Step 6: Commit 9 — the three domain policies**

```bash
cd /home/xear/govtech_de_tha
git add section1_data_pipeline/
git commit -m "feat(section1): add the three configurable email domain policies

Domain acceptability is a business policy no library can decide, because
'emailprovider' in the brief is a placeholder rather than a real domain.

Three policies are selectable at run time: tld (default, .com/.net), literal (the
brief's exact wording), and provider_allowlist (real consumer mail providers).
Only tld accepts anyone -- the other two match zero of the 4,999 applicants, which
is precisely why they are runnable rather than merely argued about in prose."
```

---

### Task 7: Assembling rejection reasons

**Files:**
- Modify: `section1_data_pipeline/src/membership_pipeline/validate.py`
- Modify: `section1_data_pipeline/tests/test_validate.py`

**Interfaces:**
- Consumes: `domain_allowed_expr`, `rfc_valid_email_expr` from Task 6; `add_derived_columns` from Task 4
- Produces: `REASON_CODES: tuple[str, ...]`, `add_rejection_reasons(df: pl.DataFrame, policy: str) -> pl.DataFrame` adding a `rejection_reasons` String column (empty string when the row passes everything)

**Note on the polars list API:** this task uses `pl.concat_list(...).list.drop_nulls().list.join(";")`. Step 1 verifies that chain works on polars 1.43.0 before anything depends on it.

- [ ] **Step 1: Verify the polars list-expression chain works**

```bash
cd /home/xear/govtech_de_tha/section1_data_pipeline
./.venv/bin/python - <<'PY'
import polars as pl
df = pl.DataFrame({"a": [True, False], "b": [False, False]})
out = df.select(
    pl.concat_list(
        pl.when(~pl.col("a")).then(pl.lit("bad_a")).otherwise(pl.lit(None, dtype=pl.String)),
        pl.when(~pl.col("b")).then(pl.lit("bad_b")).otherwise(pl.lit(None, dtype=pl.String)),
    ).list.drop_nulls().list.join(";").alias("reasons")
)
print(out["reasons"].to_list())
PY
```

Expected: `['bad_b', 'bad_a;bad_b']`

If this errors, the implementation must instead fold the reason columns with repeated `pl.when(...).then(pl.concat_str(...))` — but do not change approach unless this step actually fails.

- [ ] **Step 2: Write the failing test (append to `tests/test_validate.py`)**

```python
from membership_pipeline.transform import add_derived_columns
from membership_pipeline.validate import REASON_CODES, add_rejection_reasons

RAW_COLUMNS = ("name", "email", "date_of_birth", "mobile_no")


def reasons_for(name="Ada Lovelace", email="Ada_Lovelace@lin.com",
                dob="1815-12-10", mobile="66551251", policy="tld") -> str:
    df = pl.DataFrame(
        {"name": [name], "email": [email], "date_of_birth": [dob], "mobile_no": [mobile]},
        schema={c: pl.String for c in RAW_COLUMNS},
    )
    out = add_rejection_reasons(add_derived_columns(df), policy)
    return out["rejection_reasons"][0]


def test_fully_valid_row_has_no_reasons():
    assert reasons_for() == ""


def test_missing_name_is_rejected():
    assert reasons_for(name="   ") == "missing_name"


def test_unparseable_dob_is_rejected():
    """Reported alongside not_above_18, since an unknown birthday is not provably over 18."""
    assert reasons_for(dob="garbage") == "dob_unparseable;not_above_18"


def test_short_mobile_is_rejected():
    assert reasons_for(mobile="737931") == "mobile_not_8_digits"


def test_spaced_eight_digit_mobile_is_accepted():
    assert reasons_for(mobile="6655 1251") == ""


def test_under_18_is_rejected():
    assert reasons_for(dob="2004-01-01") == "not_above_18"


def test_disallowed_domain_is_rejected():
    assert reasons_for(email="William_Dixon@woodward-fuller.biz") == "email_domain_not_allowed"


def test_malformed_email_reports_both_email_reasons():
    assert reasons_for(email="broken") == "email_invalid_format;email_domain_not_allowed"


def test_multiple_failures_accumulate_in_declared_order():
    assert reasons_for(name="  ", mobile="123", dob="2010-05-05") == (
        "missing_name;mobile_not_8_digits;not_above_18"
    )


def test_reason_codes_are_the_documented_six():
    assert REASON_CODES == (
        "missing_name",
        "dob_unparseable",
        "mobile_not_8_digits",
        "not_above_18",
        "email_invalid_format",
        "email_domain_not_allowed",
    )
```

- [ ] **Step 3: Run the test to verify it fails**

```bash
./.venv/bin/pytest tests/test_validate.py -v
```

Expected: `ImportError: cannot import name 'REASON_CODES'`

- [ ] **Step 4: Append to `validate.py`**

```python
MOBILE_DIGITS = 8

REASON_CODES: tuple[str, ...] = (
    "missing_name",
    "dob_unparseable",
    "mobile_not_8_digits",
    "not_above_18",
    "email_invalid_format",
    "email_domain_not_allowed",
)


def _rule_expressions(policy: str) -> list[tuple[str, pl.Expr]]:
    """(reason code, expression that is True when the row PASSES that rule)."""
    return [
        ("missing_name", pl.col("name").str.strip_chars().str.len_chars() > 0),
        ("dob_unparseable", pl.col("dob_parsed").is_not_null()),
        ("mobile_not_8_digits", pl.col("mobile_no").str.len_chars() == MOBILE_DIGITS),
        ("not_above_18", pl.col("above_18")),
        ("email_invalid_format", rfc_valid_email_expr()),
        ("email_domain_not_allowed", domain_allowed_expr(policy)),
    ]


def add_rejection_reasons(df: pl.DataFrame, policy: str) -> pl.DataFrame:
    """Add `rejection_reasons`: a ';'-joined list of every failed rule.

    An empty string means the application succeeded. Reasons appear in the fixed
    order of REASON_CODES so the output is stable and diffable.
    """
    rules = _rule_expressions(policy)
    flags = [
        pl.when(passes).then(pl.lit(None, dtype=pl.String)).otherwise(pl.lit(code))
        for code, passes in rules
    ]
    return df.with_columns(
        pl.concat_list(*flags).list.drop_nulls().list.join(";").alias("rejection_reasons")
    )
```

- [ ] **Step 5: Run the test to verify it passes**

```bash
./.venv/bin/pytest tests/ -v
```

Expected: `10 passed` for the new tests, and the full suite green.

- [ ] **Step 6: Commit**

```bash
cd /home/xear/govtech_de_tha
git add section1_data_pipeline/
git commit -m "feat(section1): accumulate per-row rejection reasons

Every failed rule contributes a code, joined with ';' in a fixed declared order
so the output is stable and diffable. An empty string means success.

Reasons are attached to fully transformed rows, so a downstream engineer fixing
a rejected application sees the parsed birthday and split name, not just the raw
input that was refused."
```

---

### Task 8: Ingesting the drop folder

**Files:**
- Create: `section1_data_pipeline/src/membership_pipeline/ingest.py`
- Test: `section1_data_pipeline/tests/test_ingest.py`

**Interfaces:**
- Consumes: nothing
- Produces: `RAW_COLUMNS: tuple[str, ...]`, `discover_input_files(incoming_dir: Path) -> list[Path]`, `read_applications(paths: Sequence[Path]) -> pl.DataFrame`

**Background:** the brief says a *varying number* of datasets arrive per hour, so discovery must glob rather than name files. Every column is read as `String` — if polars infers `mobile_no` as an integer, the 304 spaced values break and any leading zero is lost.

- [ ] **Step 1: Write the failing test**

Create `section1_data_pipeline/tests/test_ingest.py`:

```python
import polars as pl
import pytest

from membership_pipeline.ingest import RAW_COLUMNS, discover_input_files, read_applications

HEADER = "name,email,date_of_birth,mobile_no\n"


def write_csv(path, *rows):
    path.write_text(HEADER + "".join(row + "\n" for row in rows), encoding="utf-8")
    return path


def test_discovery_finds_csvs_sorted_by_name(tmp_path):
    write_csv(tmp_path / "b.csv", "B B,b@x.com,2000-01-01,12345678")
    write_csv(tmp_path / "a.csv", "A A,a@x.com,2000-01-01,12345678")
    assert [p.name for p in discover_input_files(tmp_path)] == ["a.csv", "b.csv"]


def test_discovery_ignores_non_csv_and_temp_files(tmp_path):
    write_csv(tmp_path / "real.csv", "A A,a@x.com,2000-01-01,12345678")
    (tmp_path / "notes.txt").write_text("ignore me", encoding="utf-8")
    (tmp_path / ".partial.csv.tmp").write_text("ignore me", encoding="utf-8")
    assert [p.name for p in discover_input_files(tmp_path)] == ["real.csv"]


def test_discovery_of_empty_folder_returns_empty_list(tmp_path):
    assert discover_input_files(tmp_path) == []


def test_discovery_of_missing_folder_returns_empty_list(tmp_path):
    assert discover_input_files(tmp_path / "nope") == []


def test_every_column_is_read_as_string(tmp_path):
    p = write_csv(tmp_path / "a.csv", "A A,a@x.com,2000-01-01,06551251")
    df = read_applications([p])
    for column in RAW_COLUMNS:
        assert df.schema[column] == pl.String


def test_numeric_looking_mobile_keeps_its_leading_zero(tmp_path):
    p = write_csv(tmp_path / "a.csv", "A A,a@x.com,2000-01-01,06551251")
    assert read_applications([p])["mobile_no"][0] == "06551251"


def test_spaced_mobile_survives_the_read(tmp_path):
    p = write_csv(tmp_path / "a.csv", "A A,a@x.com,2000-01-01,6655 1251")
    assert read_applications([p])["mobile_no"][0] == "6655 1251"


def test_multiple_files_are_concatenated_with_their_source(tmp_path):
    a = write_csv(tmp_path / "a.csv", "A A,a@x.com,2000-01-01,12345678")
    b = write_csv(tmp_path / "b.csv", "B B,b@x.com,2000-01-02,12345679")
    df = read_applications([a, b])
    assert df.height == 2
    assert df["source_file"].to_list() == ["a.csv", "b.csv"]


def test_reading_no_files_gives_an_empty_frame_with_the_right_schema():
    df = read_applications([])
    assert df.height == 0
    assert set(RAW_COLUMNS).issubset(df.columns)
    assert "source_file" in df.columns


def test_file_with_wrong_columns_is_rejected(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("first,last\nA,B\n", encoding="utf-8")
    with pytest.raises(ValueError, match="bad.csv"):
        read_applications([bad])
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
./.venv/bin/pytest tests/test_ingest.py -v
```

Expected: `ModuleNotFoundError: No module named 'membership_pipeline.ingest'`

- [ ] **Step 3: Write `src/membership_pipeline/ingest.py`**

```python
"""Discovery and typed reading of the hourly application drop folder."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import polars as pl

RAW_COLUMNS: tuple[str, ...] = ("name", "email", "date_of_birth", "mobile_no")

_EMPTY_SCHEMA = {column: pl.String for column in (*RAW_COLUMNS, "source_file")}


def discover_input_files(incoming_dir: Path) -> list[Path]:
    """Every CSV currently in the drop folder, sorted for deterministic batches.

    The brief says a varying number of datasets arrive each hour, so files are
    globbed rather than named. Partially written files use a `.tmp` suffix and a
    leading dot, so `*.csv` excludes them.
    """
    if not incoming_dir.is_dir():
        return []
    return sorted(p for p in incoming_dir.glob("*.csv") if p.is_file())


def read_applications(paths: Sequence[Path]) -> pl.DataFrame:
    """Read and concatenate application CSVs, tagging each row with its source.

    `infer_schema_length=0` forces every column to String. Without it polars reads
    `mobile_no` as an integer, which discards leading zeros and fails outright on
    the 304 values containing a space.
    """
    if not paths:
        return pl.DataFrame(schema=_EMPTY_SCHEMA)

    frames = []
    for path in paths:
        frame = pl.read_csv(path, infer_schema_length=0)
        missing = set(RAW_COLUMNS) - set(frame.columns)
        if missing:
            raise ValueError(
                f"{path.name} is missing required columns: {sorted(missing)}"
            )
        frames.append(
            frame.select(*RAW_COLUMNS).with_columns(
                pl.lit(path.name).alias("source_file")
            )
        )
    return pl.concat(frames, how="vertical")
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
./.venv/bin/pytest tests/test_ingest.py -v
```

Expected: `10 passed`

- [ ] **Step 5: Commit**

```bash
cd /home/xear/govtech_de_tha
git add section1_data_pipeline/
git commit -m "feat(section1): discover and read the hourly drop folder

Files are globbed rather than named, because the brief specifies a varying
number of datasets per hour. Results are tagged with source_file for traceability.

Every column is forced to String: polars would otherwise infer mobile_no as an
integer, discarding leading zeros and mangling the 304 values with a space."
```

---

### Task 9: Batch orchestration, atomic output and archiving

**Files:**
- Create: `section1_data_pipeline/src/membership_pipeline/pipeline.py`
- Create: `section1_data_pipeline/src/membership_pipeline/__main__.py`
- Create: `section1_data_pipeline/tests/conftest.py`
- Test: `section1_data_pipeline/tests/test_pipeline.py`

**Interfaces:**
- Consumes: everything above
- Produces: `BatchResult` dataclass (`batch_id: str`, `input_rows: int`, `successful_rows: int`, `unsuccessful_rows: int`, `source_files: list[str]`, `successful_path: Path | None`, `unsuccessful_path: Path | None`); `SUCCESS_COLUMNS`/`FAILURE_COLUMNS: tuple[str, ...]`; `atomic_write_csv(df, path) -> None`; `archive_inputs(paths, archive_dir, batch_id) -> list[Path]`; `run_batch(batch_id: str, config: Config, archive: bool = True) -> BatchResult`

- [ ] **Step 1: Copy the raw datasets into the drop folder**

The repo-root CSVs are immutable inputs; the pipeline consumes copies.

```bash
cd /home/xear/govtech_de_tha
cp applications_dataset_1.csv applications_dataset_2.csv \
   section1_data_pipeline/data/incoming/
ls -1 section1_data_pipeline/data/incoming/
```

Expected: both filenames listed.

- [ ] **Step 2: Write the shared fixture**

Create `section1_data_pipeline/tests/conftest.py`:

```python
import shutil
from pathlib import Path

import pytest

from membership_pipeline.config import Config

REPO_ROOT = Path(__file__).resolve().parents[2]
RAW_DATASETS = (
    REPO_ROOT / "applications_dataset_1.csv",
    REPO_ROOT / "applications_dataset_2.csv",
)


@pytest.fixture
def data_root(tmp_path: Path) -> Path:
    for name in ("incoming", "archive", "successful", "unsuccessful"):
        (tmp_path / name).mkdir()
    return tmp_path


@pytest.fixture
def config(data_root: Path) -> Config:
    return Config(data_root=data_root, email_domain_policy="tld")


@pytest.fixture
def real_datasets(data_root: Path) -> Path:
    """The drop folder seeded with both real datasets (4,999 rows)."""
    for dataset in RAW_DATASETS:
        shutil.copy(dataset, data_root / "incoming" / dataset.name)
    return data_root
```

- [ ] **Step 3: Write the failing test**

Create `section1_data_pipeline/tests/test_pipeline.py`:

```python
import polars as pl
import pytest

from membership_pipeline.config import Config
from membership_pipeline.pipeline import (
    FAILURE_COLUMNS,
    SUCCESS_COLUMNS,
    atomic_write_csv,
    run_batch,
)

BATCH = "20260723T1000"


def test_atomic_write_leaves_no_temp_file(tmp_path):
    target = tmp_path / "out.csv"
    atomic_write_csv(pl.DataFrame({"a": [1]}), target)
    assert target.exists()
    assert list(tmp_path.iterdir()) == [target]


def test_atomic_write_overwrites_an_existing_file(tmp_path):
    target = tmp_path / "out.csv"
    atomic_write_csv(pl.DataFrame({"a": [1]}), target)
    atomic_write_csv(pl.DataFrame({"a": [2]}), target)
    assert pl.read_csv(target)["a"].to_list() == [2]


def test_end_to_end_split_matches_the_baseline(real_datasets, config):
    result = run_batch(BATCH, config)
    assert result.input_rows == 4999
    assert result.successful_rows == 706
    assert result.unsuccessful_rows == 4293


def test_every_input_row_is_accounted_for(real_datasets, config):
    result = run_batch(BATCH, config)
    assert result.successful_rows + result.unsuccessful_rows == result.input_rows


def test_output_columns_match_the_contract(real_datasets, config):
    result = run_batch(BATCH, config)
    assert tuple(pl.read_csv(result.successful_path).columns) == SUCCESS_COLUMNS
    assert tuple(pl.read_csv(result.unsuccessful_path).columns) == FAILURE_COLUMNS


def test_per_rule_failure_counts_match_the_baseline(real_datasets, config):
    result = run_batch(BATCH, config)
    reasons = pl.read_csv(result.unsuccessful_path)["rejection_reasons"]
    counts = {
        code: reasons.str.contains(code).sum()
        for code in ("mobile_not_8_digits", "not_above_18", "email_domain_not_allowed")
    }
    assert counts == {
        "mobile_not_8_digits": 3758,
        "not_above_18": 1063,
        "email_domain_not_allowed": 1476,
    }


def test_known_membership_id_appears_in_the_successful_output(real_datasets, config):
    result = run_batch(BATCH, config)
    ids = pl.read_csv(result.successful_path)["membership_id"].to_list()
    assert ids.count("Williamson_2b72a") == 2, "the documented ID collision"


def test_inputs_are_archived_under_the_batch_id(real_datasets, config):
    run_batch(BATCH, config)
    assert list(config.incoming_dir.glob("*.csv")) == []
    archived = sorted(p.name for p in (config.archive_dir / BATCH).glob("*.csv"))
    assert archived == ["applications_dataset_1.csv", "applications_dataset_2.csv"]


def test_rerunning_the_same_batch_is_idempotent(real_datasets, config):
    first = run_batch(BATCH, config)
    # A retry re-reads the archived inputs; simulate by copying them back.
    for path in (config.archive_dir / BATCH).glob("*.csv"):
        path.rename(config.incoming_dir / path.name)
    second = run_batch(BATCH, config)

    assert second.successful_rows == first.successful_rows
    assert second.unsuccessful_rows == first.unsuccessful_rows
    assert len(list(config.successful_dir.glob("*.csv"))) == 1


def test_empty_drop_folder_is_a_no_op(config):
    result = run_batch(BATCH, config)
    assert result.input_rows == 0
    assert result.successful_path is None
    assert list(config.successful_dir.iterdir()) == []


def test_literal_policy_yields_no_successful_applications(real_datasets, data_root):
    """Demonstrates why the brief's literal wording is not the default."""
    literal = Config(data_root=data_root, email_domain_policy="literal")
    result = run_batch(BATCH, literal)
    assert result.successful_rows == 0
    assert result.unsuccessful_rows == 4999


def test_provider_allowlist_policy_yields_no_successful_applications(real_datasets, data_root):
    allowlist = Config(data_root=data_root, email_domain_policy="provider_allowlist")
    result = run_batch(BATCH, allowlist)
    assert result.successful_rows == 0
```

- [ ] **Step 4: Run the test to verify it fails**

```bash
./.venv/bin/pytest tests/test_pipeline.py -v
```

Expected: `ModuleNotFoundError: No module named 'membership_pipeline.pipeline'`

- [ ] **Step 5: Write `src/membership_pipeline/pipeline.py`**

```python
"""Batch orchestration: ingest, transform, validate, split, publish, archive."""

from __future__ import annotations

import logging
import os
import shutil
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from membership_pipeline.config import Config
from membership_pipeline.ingest import discover_input_files, read_applications
from membership_pipeline.membership import membership_id_expr
from membership_pipeline.transform import add_derived_columns
from membership_pipeline.validate import add_rejection_reasons

logger = logging.getLogger(__name__)

SHARED_COLUMNS: tuple[str, ...] = (
    "first_name",
    "last_name",
    "date_of_birth",
    "email",
    "mobile_no",
    "above_18",
)
SUCCESS_COLUMNS: tuple[str, ...] = (*SHARED_COLUMNS, "membership_id")

# The unsuccessful file also carries the applicant's original, untransformed values.
# `add_derived_columns` overwrites date_of_birth and mobile_no in place, so without
# these a row rejected as dob_unparseable would show an empty date_of_birth and no
# trace of what the applicant actually typed -- exactly what a human diagnosing the
# rejection needs. Successful rows never need them.
FAILURE_COLUMNS: tuple[str, ...] = (
    *SHARED_COLUMNS,
    "raw_date_of_birth",
    "raw_mobile_no",
    "rejection_reasons",
)


@dataclass
class BatchResult:
    batch_id: str
    input_rows: int = 0
    successful_rows: int = 0
    unsuccessful_rows: int = 0
    source_files: list[str] = field(default_factory=list)
    successful_path: Path | None = None
    unsuccessful_path: Path | None = None


def atomic_write_csv(df: pl.DataFrame, path: Path) -> None:
    """Publish a CSV by rename so readers never observe a partial file.

    `write_csv` is not atomic, so buffering the frame in memory shrinks the
    partial-read window without closing it. The temp file sits in the *same*
    directory because `os.replace` is only atomic within one filesystem, and is
    named `.<stem>.tmp` so a downstream `*.csv` glob cannot match it.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.tmp"
    try:
        df.write_csv(tmp)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def archive_inputs(paths: Sequence[Path], archive_dir: Path, batch_id: str) -> list[Path]:
    """Move consumed inputs into `archive/<batch_id>/`.

    A move, never a delete: if anything downstream is wrong the batch can be
    replayed. Called last, so a mid-pipeline failure leaves inputs in place.
    """
    destination = archive_dir / batch_id
    destination.mkdir(parents=True, exist_ok=True)
    return [Path(shutil.move(str(path), destination / path.name)) for path in paths]


def run_batch(batch_id: str, config: Config, archive: bool = True) -> BatchResult:
    """Process every CSV currently in the drop folder as one consolidated batch."""
    inputs = discover_input_files(config.incoming_dir)
    result = BatchResult(batch_id=batch_id, source_files=[p.name for p in inputs])

    if not inputs:
        logger.info("Batch %s: drop folder is empty, nothing to do", batch_id)
        return result

    raw = read_applications(inputs)
    result.input_rows = raw.height

    processed = add_rejection_reasons(
        add_derived_columns(raw), config.email_domain_policy
    )

    successful = processed.filter(pl.col("rejection_reasons") == "").with_columns(
        membership_id_expr().alias("membership_id")
    )
    unsuccessful = processed.filter(pl.col("rejection_reasons") != "")

    result.successful_rows = successful.height
    result.unsuccessful_rows = unsuccessful.height

    result.successful_path = config.successful_dir / f"successful_{batch_id}.csv"
    result.unsuccessful_path = config.unsuccessful_dir / f"unsuccessful_{batch_id}.csv"
    atomic_write_csv(successful.select(*SUCCESS_COLUMNS), result.successful_path)
    atomic_write_csv(unsuccessful.select(*FAILURE_COLUMNS), result.unsuccessful_path)

    if archive:
        archive_inputs(inputs, config.archive_dir, batch_id)

    logger.info(
        "Batch %s: %d rows in -> %d successful, %d unsuccessful (policy=%s)",
        batch_id, result.input_rows, result.successful_rows,
        result.unsuccessful_rows, config.email_domain_policy,
    )
    return result
```

- [ ] **Step 6: Write the CLI entrypoint**

Create `section1_data_pipeline/src/membership_pipeline/__main__.py`:

```python
"""Run one batch from the command line: `python -m membership_pipeline`."""

from __future__ import annotations

import argparse
import logging
from datetime import UTC, datetime

from membership_pipeline.config import load_config
from membership_pipeline.pipeline import run_batch


def main() -> int:
    parser = argparse.ArgumentParser(description="Process one membership application batch.")
    parser.add_argument(
        "--batch-id",
        default=datetime.now(UTC).strftime("%Y%m%dT%H00"),
        help="Batch identifier; defaults to the current UTC hour.",
    )
    parser.add_argument(
        "--no-archive",
        action="store_true",
        help="Leave consumed inputs in the drop folder (useful for repeated local runs).",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    config = load_config()
    result = run_batch(args.batch_id, config, archive=not args.no_archive)

    print(
        f"batch={result.batch_id} in={result.input_rows} "
        f"successful={result.successful_rows} unsuccessful={result.unsuccessful_rows}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 7: Run the full test suite**

```bash
cd /home/xear/govtech_de_tha/section1_data_pipeline
./.venv/bin/pytest tests/ -v
```

Expected: all tests pass, including `test_end_to_end_split_matches_the_baseline` asserting 4,999 → 706 + 4,293.

- [ ] **Step 8: Run the pipeline for real and confirm the output**

```bash
cd /home/xear/govtech_de_tha/section1_data_pipeline
./.venv/bin/python -m membership_pipeline --batch-id 20260723T1000
wc -l data/successful/*.csv data/unsuccessful/*.csv
head -3 data/successful/successful_20260723T1000.csv
```

Expected: `batch=20260723T1000 in=4999 successful=706 unsuccessful=4293`, a 707-line successful file (706 + header) and a 4,294-line unsuccessful file.

- [ ] **Step 9: Commit 12 — output publishing and archiving primitives**

**Do this task in three passes**, so each commit is a plain `git add` of a green tree. Steps 1–8
above give the complete code; split it as follows and complete each pass fully before the next.

| | Pass A (commit 12) | Pass B (commit 13) | Pass C (commit 14) |
|---|---|---|---|
| files | `conftest.py`, `pipeline.py` imports + `atomic_write_csv` + `archive_inputs` | `pipeline.py` `BatchResult`, column tuples, `run_batch` | `__main__.py` |
| tests | `test_atomic_write_leaves_no_temp_file`, `test_atomic_write_overwrites_an_existing_file` | every remaining test in `test_pipeline.py` | none |

`atomic_write_csv` and `archive_inputs` are self-contained file-handling utilities with no
dependency on `run_batch`, so pass A is green and revertible on its own.

```bash
cd /home/xear/govtech_de_tha
./section1_data_pipeline/.venv/bin/pytest section1_data_pipeline/tests/ -q
git add section1_data_pipeline/tests/conftest.py \
        section1_data_pipeline/src/membership_pipeline/pipeline.py \
        section1_data_pipeline/tests/test_pipeline.py
git commit -m "feat(section1): publish outputs atomically and archive consumed inputs

write_csv is not atomic, so buffering the frame in memory shrinks the window in
which a downstream reader sees a partial file without closing it. Outputs are
now written to a temp file and published with os.replace.

Three details are load-bearing: the temp file sits in the same directory, because
os.replace is only atomic within one filesystem; it is named .<name>.tmp so a
downstream *.csv glob cannot match it; and os.replace rather than os.rename is
used because a batch retry must be able to overwrite an existing target.

Archiving moves rather than deletes, so a batch is always replayable."
```

Confirm the suite is still green at this commit:

```bash
cd section1_data_pipeline && ./.venv/bin/pytest tests/ -q
```

- [ ] **Step 10: Commit 13 — batch orchestration**

```bash
cd /home/xear/govtech_de_tha
git add section1_data_pipeline/src/membership_pipeline/pipeline.py \
        section1_data_pipeline/tests/test_pipeline.py
git commit -m "feat(section1): orchestrate a batch end to end

run_batch consolidates every CSV in the drop folder into one batch, transforms
and validates all rows, splits on rejection_reasons, publishes both outputs and
archives the inputs it consumed.

Archiving is the last step, so a failure anywhere earlier leaves the inputs in
place for a clean retry. Re-running the same batch id overwrites rather than
appends, which the idempotency test pins.

Verified against the real datasets: 4,999 rows in, 706 successful, 4,293
unsuccessful, with per-rule failure counts matching the documented baseline."
```

- [ ] **Step 11: Commit 14 — the command-line entrypoint**

```bash
cd /home/xear/govtech_de_tha
git add section1_data_pipeline/src/membership_pipeline/__main__.py
git commit -m "feat(section1): add the command-line entrypoint

Runs a single batch via 'python -m membership_pipeline'. The batch id defaults to
the current UTC hour, and --no-archive supports repeated local runs against the
same input files without having to restore the drop folder each time."
```

---

### Task 10: Airflow DAG in Docker

**Files:**
- Create: `section1_data_pipeline/dags/membership_applications_dag.py`
- Create: `section1_data_pipeline/docker-compose.yaml`

**Interfaces:**
- Consumes: `run_batch`, `discover_input_files`, `archive_inputs`, `load_config` from the package
- Produces: an `@hourly` DAG named `membership_applications`

**Note:** the DAG uses Airflow's TaskFlow API (`@dag`/`@task`), which is stable across Airflow 2.4+ and 3.x. Task boundaries mirror the spec: `discover_batch → process_batch → reconcile → archive_inputs`, with archiving last so failures leave inputs replayable.

- [ ] **Step 1: Write the DAG**

Create `section1_data_pipeline/dags/membership_applications_dag.py`:

```python
"""Hourly orchestration of the membership application pipeline.

Only orchestration lives here. All processing logic is in the membership_pipeline
package so it stays unit-testable without an Airflow runtime.
"""

from __future__ import annotations

import pendulum
from airflow.decorators import dag, task

from membership_pipeline.config import load_config
from membership_pipeline.ingest import discover_input_files
from membership_pipeline.pipeline import archive_inputs, run_batch


@dag(
    dag_id="membership_applications",
    schedule="@hourly",
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    catchup=False,
    # One run at a time: two concurrent runs would race the same drop folder.
    max_active_runs=1,
    tags=["section1", "membership"],
)
def membership_applications():

    @task
    def discover(data_interval_start=None) -> dict:
        """Snapshot the drop folder and derive a deterministic batch id.

        The id comes from the logical date, so a retry reuses it and overwrites
        its outputs instead of appending a duplicate batch.
        """
        config = load_config()
        files = discover_input_files(config.incoming_dir)
        return {
            "batch_id": data_interval_start.strftime("%Y%m%dT%H%M"),
            "files": [str(p) for p in files],
        }

    @task
    def process(batch: dict) -> dict:
        """Transform, validate and publish. Archiving is deliberately excluded."""
        config = load_config()
        result = run_batch(batch["batch_id"], config, archive=False)
        return {
            "batch_id": result.batch_id,
            "input_rows": result.input_rows,
            "successful_rows": result.successful_rows,
            "unsuccessful_rows": result.unsuccessful_rows,
            "files": batch["files"],
        }

    @task
    def reconcile(summary: dict) -> dict:
        """Fail the run if any row went missing between input and outputs."""
        total = summary["successful_rows"] + summary["unsuccessful_rows"]
        if total != summary["input_rows"]:
            raise ValueError(
                f"Row count mismatch in batch {summary['batch_id']}: "
                f"{summary['input_rows']} in but {total} written"
            )
        return summary

    @task
    def archive(summary: dict) -> list[str]:
        """The commit point: only reached once outputs are written and reconciled."""
        from pathlib import Path

        config = load_config()
        paths = [Path(f) for f in summary["files"] if Path(f).exists()]
        moved = archive_inputs(paths, config.archive_dir, summary["batch_id"])
        return [str(p) for p in moved]

    archive(reconcile(process(discover())))


membership_applications()
```

- [ ] **Step 2: Write the Docker Compose stack**

Create `section1_data_pipeline/docker-compose.yaml`:

```yaml
# Minimal Airflow stack for the membership application pipeline.
# The pipeline package is mounted and added to PYTHONPATH rather than baked into
# an image, so code edits take effect without a rebuild.
x-airflow-common: &airflow-common
  image: apache/airflow:2.10.5-python3.12
  environment: &airflow-env
    AIRFLOW__CORE__EXECUTOR: LocalExecutor
    AIRFLOW__CORE__LOAD_EXAMPLES: "false"
    AIRFLOW__DATABASE__SQL_ALCHEMY_CONN: postgresql+psycopg2://airflow:airflow@postgres:5432/airflow
    PYTHONPATH: /opt/airflow/src
    PIPELINE_DATA_ROOT: /opt/airflow/data
    EMAIL_DOMAIN_POLICY: tld
    _PIP_ADDITIONAL_REQUIREMENTS: polars==1.43.0 email-validator==2.3.0
  volumes:
    - ./dags:/opt/airflow/dags
    - ./src:/opt/airflow/src
    - ./data:/opt/airflow/data
    - ./logs:/opt/airflow/logs
  depends_on:
    postgres:
      condition: service_healthy

services:
  postgres:
    image: postgres:16
    environment:
      POSTGRES_USER: airflow
      POSTGRES_PASSWORD: airflow
      POSTGRES_DB: airflow
    healthcheck:
      test: ["CMD", "pg_isready", "-U", "airflow"]
      interval: 5s
      retries: 10
    volumes:
      - airflow-db:/var/lib/postgresql/data

  airflow-init:
    <<: *airflow-common
    command: >
      bash -c "airflow db migrate &&
               airflow users create --username admin --password admin
               --firstname Admin --lastname User --role Admin --email admin@example.com
               || true"
    restart: on-failure

  airflow-webserver:
    <<: *airflow-common
    command: webserver
    ports:
      - "8080:8080"
    depends_on:
      airflow-init:
        condition: service_completed_successfully
      postgres:
        condition: service_healthy

  airflow-scheduler:
    <<: *airflow-common
    command: scheduler
    depends_on:
      airflow-init:
        condition: service_completed_successfully
      postgres:
        condition: service_healthy

volumes:
  airflow-db:
```

- [ ] **Step 3: Verify the pinned image exists before relying on it**

```bash
cd /home/xear/govtech_de_tha/section1_data_pipeline
docker pull apache/airflow:2.10.5-python3.12
```

Expected: the pull succeeds. If the tag is unavailable, run `docker search`/check Docker Hub for the nearest available `apache/airflow:2.x-python3.12` tag and update the `image:` line — do not switch to `latest`, the pin is deliberate.

- [ ] **Step 4: Restore the drop folder and start the stack**

Task 9 archived the inputs, so put them back before the DAG runs.

```bash
cd /home/xear/govtech_de_tha
cp applications_dataset_1.csv applications_dataset_2.csv \
   section1_data_pipeline/data/incoming/
cd section1_data_pipeline
mkdir -p logs
echo "logs/" >> .gitignore
docker compose up -d
docker compose ps
```

Expected: `postgres`, `airflow-webserver` and `airflow-scheduler` all running; `airflow-init` exited 0.

- [ ] **Step 5: Confirm the DAG parses with no import errors**

```bash
cd /home/xear/govtech_de_tha/section1_data_pipeline
docker compose exec airflow-scheduler airflow dags list-import-errors
docker compose exec airflow-scheduler airflow dags list | grep membership
```

Expected: no import errors, and `membership_applications` listed. An import error here almost always means `PYTHONPATH=/opt/airflow/src` is not resolving — check the `./src` mount.

- [ ] **Step 6: Trigger the DAG and verify the run**

```bash
cd /home/xear/govtech_de_tha/section1_data_pipeline
docker compose exec airflow-scheduler \
  airflow dags test membership_applications 2026-07-23T10:00:00+00:00
ls -1 data/successful/ data/unsuccessful/ data/archive/
wc -l data/successful/*.csv data/unsuccessful/*.csv
```

Expected: all four tasks succeed; the successful file has 707 lines and the unsuccessful file 4,294; both inputs now sit under `data/archive/<batch_id>/`; `data/incoming/` is empty.

- [ ] **Step 7: Commit 15 — the DAG**

Commit the DAG separately from the infrastructure that runs it: the orchestration logic and the
container stack fail for different reasons and should revert independently.

```bash
cd /home/xear/govtech_de_tha
git add section1_data_pipeline/dags/membership_applications_dag.py
git commit -m "feat(section1): add the hourly Airflow DAG

Runs discover -> process -> reconcile -> archive, hourly, with catchup disabled
and max_active_runs=1 so two runs cannot race the same drop folder.

reconcile fails the run if input rows do not equal successful plus unsuccessful,
turning a silent data-loss bug into a visible task failure. Archiving is a
separate final task, so a failure anywhere earlier leaves inputs replayable. The
batch id derives from the logical date, so a retry overwrites its own outputs
rather than producing a duplicate batch.

Only orchestration lives here; all processing logic stays in the package so it
remains unit-testable without an Airflow runtime."
```

- [ ] **Step 8: Commit 16 — the Docker stack**

```bash
cd /home/xear/govtech_de_tha
git add section1_data_pipeline/docker-compose.yaml section1_data_pipeline/.gitignore
git commit -m "feat(section1): add the Dockerised Airflow stack

Postgres, init, webserver and scheduler on LocalExecutor, with the image tag
pinned rather than tracking latest.

The pipeline package is mounted and added to PYTHONPATH instead of being baked
into an image, so pipeline changes take effect without a rebuild and the
orchestration layer stays separable from the processing layer.

Verified: the DAG parses with no import errors and a full 'airflow dags test' run
produces 706 successful and 4,293 unsuccessful applications."
```

---

### Task 11: Documentation and processed datasets

**Files:**
- Create: `section1_data_pipeline/README.md`
- Commit: the processed output datasets

- [ ] **Step 1: Regenerate the outputs with a clean, reproducible batch**

```bash
cd /home/xear/govtech_de_tha
rm -rf section1_data_pipeline/data/archive/* \
       section1_data_pipeline/data/successful/*.csv \
       section1_data_pipeline/data/unsuccessful/*.csv
cp applications_dataset_1.csv applications_dataset_2.csv \
   section1_data_pipeline/data/incoming/
cd section1_data_pipeline
./.venv/bin/python -m membership_pipeline --batch-id 20260723T1000
```

Expected: `batch=20260723T1000 in=4999 successful=706 unsuccessful=4293`

- [ ] **Step 2: Record the counts under each email policy for the README**

```bash
cd /home/xear/govtech_de_tha/section1_data_pipeline
for policy in tld literal provider_allowlist; do
  cp ../applications_dataset_1.csv ../applications_dataset_2.csv data/incoming/ 2>/dev/null
  EMAIL_DOMAIN_POLICY=$policy ./.venv/bin/python -m membership_pipeline \
    --batch-id "policy_$policy" --no-archive
done
```

Expected: `tld` → 706, `literal` → 0, `provider_allowlist` → 0. Delete the `policy_*` output files afterwards:

```bash
rm -f data/successful/successful_policy_*.csv data/unsuccessful/unsuccessful_policy_*.csv
```

- [ ] **Step 3: Write `section1_data_pipeline/README.md`**

The document must contain these sections, using the measured numbers verified above:

1. **Overview** — what the pipeline does and the hourly cadence.
2. **Quick start** — venv creation, then **`pip install -e .`** (not merely
   `pip install -r requirements.txt`), `python -m membership_pipeline`, and `docker compose up -d`
   plus the Airflow UI at `localhost:8080` (admin/admin).
   **The editable install is required, not optional.** `pyproject.toml` sets
   `pythonpath = ["src"]` for pytest only, so the test suite passes without it while
   `python -m membership_pipeline` fails with `ModuleNotFoundError` — exactly the command a
   grader runs first. Installing with `-e .` also pulls the pinned dependencies from
   `pyproject.toml`, so it replaces the `requirements.txt` step rather than adding to it.
   Verify the documented command actually runs before writing that it does.
   The Docker step must also tell the reader to create `.env` first —
   `echo "AIRFLOW_UID=$(id -u)" > .env` — because the compose file runs every Airflow service
   as `${AIRFLOW_UID:-50000}:0` and the bind-mounted `logs/` and `data/` directories are owned
   by the host user. `.env.example` documents this; `.env` itself is git-ignored because the
   value is host-specific. Skipping it no longer breaks the stack — `airflow-init` runs as root
   and repairs ownership — but the host-side outputs then end up owned by uid 50000, which the
   host user may need elevated permissions to remove.
   The quick start must also tell the reader to **wait for the services to come up** before
   checking the DAG. `_PIP_ADDITIONAL_REQUIREMENTS` installs polars and email-validator at
   container start, so a check run seconds after `docker compose up` can report a transient
   `ModuleNotFoundError: polars` that resolves itself. Only `postgres` defines a healthcheck, so
   the Airflow services show `Up` and never `(healthy)` — do not tell the reader to wait for
   `(healthy)`. Tell them to wait until `airflow dags list-import-errors` reports none, which is
   the condition that actually matters.
3. **Repository layout** — the file tree from this plan with a one-line purpose per module.
4. **Success criteria** — the four rules from the brief, each with its reason code.
5. **Assumptions and judgment calls**, each with its justification:
   - the email rule, with the three-policy table (`tld` 706 / `literal` 0 / `provider_allowlist` 0) and why `tld` is the default
   - why MX deliverability checking was rejected
   - the 2003-12-31 age cutoff, and that no row falls on the 2004-01-01 boundary so both readings agree
   - the four date formats and the separator rule that disambiguates 978 rows
   - honorific stripping, validated by all 4,999 names reducing to two tokens
   - membership IDs not being unique, with the `Williamson_2b72a` example
6. **Output contract** — both schemas with a sample row each.
7. **Results** — the 4,999 → 706 + 4,293 split and the per-rule failure counts.
8. **Scheduling** — the DAG's four tasks, why archiving is last, and how the batch id makes retries idempotent.
9. **Testing** — how to run `pytest` and what the end-to-end test asserts.

- [ ] **Step 4: Verify the README's claims against the actual output**

```bash
cd /home/xear/govtech_de_tha/section1_data_pipeline
wc -l data/successful/successful_20260723T1000.csv data/unsuccessful/unsuccessful_20260723T1000.csv
head -2 data/successful/successful_20260723T1000.csv
./.venv/bin/pytest tests/ -q
```

Expected: 707 and 4,294 lines respectively, and the full suite green. Fix the README if any number disagrees.

- [ ] **Step 5: Commit 17 — the processed datasets**

Data and prose revert independently: regenerating the outputs should not require touching the
README, and vice versa.

```bash
cd /home/xear/govtech_de_tha
git add section1_data_pipeline/data/successful section1_data_pipeline/data/unsuccessful
git commit -m "chore(section1): add the processed application datasets

The processed output the brief asks to be submitted: 706 successful applications
with minted membership IDs, and 4,293 unsuccessful ones carrying the reason each
was rejected.

Produced from the two supplied datasets under the default tld email policy."
```

- [ ] **Step 6: Commit 18 — the documentation**

```bash
cd /home/xear/govtech_de_tha
git add section1_data_pipeline/README.md
git commit -m "docs(section1): document the pipeline and its judgment calls

Covers the success criteria, output contract, scheduling model and test strategy.

Records every judgment call with the evidence behind it, most importantly the
email rule: the brief's literal wording matches zero of the 4,999 applicants, and
so does reading it as 'a real email provider', because none of the 3,351 distinct
domains is one. The tld reading is the only one that accepts anyone, and all
three remain runnable so the claim can be checked rather than taken on trust."
```

---

## Self-Review

**Spec coverage.** Every section of the spec maps to a task: §4.1 email policy → Tasks 1 and 6; §4.2 age cutoff → Tasks 1 and 4; §4.3 name splitting → Task 3; §4.4 ID collision → Task 5; §4.5 unparseable dates → Tasks 2 and 7; §5 architecture → the file structure; §6 data flow → Task 9; §7 output contract → Task 9; §8 validation rules → Task 7; §9 batch/idempotency/atomic publish → Task 9; §10 orchestration → Task 10; §11 testing → distributed across every task; §12 expected results → Task 9's end-to-end test; §13 risks → each mitigation has a test.

**Placeholder scan.** No TBD/TODO markers; every code step contains complete runnable code; every command has an expected output.

**Type consistency.** `parse_dob_expr`, `core_name_expr`, `first_name_expr`, `last_name_expr`, `normalised_mobile_expr`, `formatted_dob_expr`, `above_18_expr`, `add_derived_columns`, `membership_id`, `membership_id_expr`, `is_rfc_valid_email`, `rfc_valid_email_expr`, `domain_allowed_expr`, `add_rejection_reasons`, `discover_input_files`, `read_applications`, `atomic_write_csv`, `archive_inputs`, `run_batch` are each defined once and referenced with identical names and signatures throughout.

**Known deviation to watch.** Task 10 pins `apache/airflow:2.10.5-python3.12`. Step 3 verifies the tag pulls before anything depends on it; if the pin has to move, the DAG code itself is unaffected because the TaskFlow API is stable across Airflow 2.4+ and 3.x.
