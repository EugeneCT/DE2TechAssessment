# Section 2 — sales database.
#
# Pinned to 16, not `latest`: the DDL (identity columns, GENERATED ALWAYS AS ... STORED)
# targets a known Postgres feature set, and `latest` would drift the base image and the
# schema apart without warning.
FROM postgres:16

# The official image runs every *.sh / *.sql / *.sql.gz file in
# /docker-entrypoint-initdb.d/, in lexical (C-locale) order, but only on a first start
# against an empty data directory ($PGDATA). Prefixing with 01_ leaves room for later
# tasks (seed data, then queries) to add 02_*.sql / 03_*.sql without touching this file.
COPY initdb/01_schema.sql /docker-entrypoint-initdb.d/01_schema.sql

# seed/members.csv is Section 1's real successful-applications output (706 rows) --
# copied into the image so 02_seed_members.sql's server-side COPY works with no host
# mount and no dependency on section1_data_pipeline/ existing outside this build context.
# See seed/members.csv and initdb/02_seed_members.sql for provenance and refresh steps.
COPY seed/members.csv /seed/members.csv
COPY initdb/02_seed_members.sql /docker-entrypoint-initdb.d/02_seed_members.sql

# Deterministic synthetic sales catalogue and transaction history (assumptions.md S2.9) --
# no sales data exists anywhere in the brief's inputs.
COPY initdb/03_seed_sales.sql /docker-entrypoint-initdb.d/03_seed_sales.sql

# Section 3, Design 1 -- role-based access strategy (assumptions.md S3.1-S3.7). Runs
# last, after schema and seed data both exist, so the roles' grants have real tables
# and rows to point at. See section3_system_design/design1_database_access/README.md.
COPY initdb/04_roles.sql /docker-entrypoint-initdb.d/04_roles.sql

# Development-only defaults so `docker build` + `docker run -p 5432:5432 <image>`
# stands up a working database with no extra flags, matching Section 1's
# docker-compose.yaml (postgres/postgres user "airflow"/"airflow") in spirit. Override
# all three with `-e` (or docker-compose.yml's environment:) for anything beyond a
# local demo — the image never assumes these values are secret.
ENV POSTGRES_DB=sales \
    POSTGRES_USER=sales_admin \
    POSTGRES_PASSWORD=sales_admin_dev_only
