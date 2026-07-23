-- Section 2 seed -- members.
--
-- Source: section1_data_pipeline/data/successful/successful_20260723T1000.csv, the actual
-- output of Section 1's pipeline for batch 20260723T1000 (706 successful applicants out of
-- 4,999 inputs). Copied verbatim into seed/members.csv and committed there; this is the
-- deliberate interface between Section 1 and Section 2 (Section 2's brief: "You may use the
-- processed datasets from section 1 as reference"). See assumptions.md S2.9 / S2.11 / A6.
--
-- To refresh after a new Section 1 run:
--   cp section1_data_pipeline/data/successful/successful_<new-batch-id>.csv \
--      section2_database/seed/members.csv
-- then update the COPY/Dockerfile filename references and the joined_at literal below to
-- match the new batch id, and rebuild the image.
--
-- date_of_birth arrives as an unquoted YYYYMMDD string (e.g. 19750827); cast via
-- to_date(..., 'YYYYMMDD'). joined_at is fixed to the timestamp encoded in the batch id
-- itself (2026-07-23T10:00 UTC) -- not fabricated, not now() -- per assumptions.md S2.10.

BEGIN;

CREATE TEMP TABLE members_staging (
    first_name     TEXT,
    last_name      TEXT,
    date_of_birth  TEXT,
    email          TEXT,
    mobile_no      TEXT,
    above_18       BOOLEAN,
    membership_id  TEXT
) ON COMMIT DROP;

-- Path is inside the image (COPY seed/members.csv /seed/members.csv in the Dockerfile),
-- not a host path -- this runs server-side once the container's data directory is
-- first initialized.
COPY members_staging FROM '/seed/members.csv' WITH (FORMAT csv, HEADER true);

INSERT INTO members (
    membership_id, first_name, last_name, email, date_of_birth, mobile_no, above_18,
    status, joined_at
)
SELECT
    membership_id,
    first_name,
    last_name,
    email,
    to_date(date_of_birth, 'YYYYMMDD'),
    mobile_no,
    above_18,
    'active',
    TIMESTAMPTZ '2026-07-23 10:00:00+00'
FROM members_staging;

-- Assertion, not a silent hope: fails the whole init loudly if the load doesn't match
-- Section 1's known output. 706 rows, 705 distinct membership_id -- the Williamson_2b72a
-- collision documented in assumptions.md A6. A future refresh with a different batch will
-- need this updated too; that is the point of it being an assertion, not a comment.
DO $$
DECLARE
    total_count    BIGINT;
    distinct_count BIGINT;
BEGIN
    SELECT count(*), count(DISTINCT membership_id)
    INTO total_count, distinct_count
    FROM members;

    IF total_count <> 706 THEN
        RAISE EXCEPTION 'members seed: expected 706 rows, found %', total_count;
    END IF;

    IF distinct_count <> 705 THEN
        RAISE EXCEPTION
            'members seed: expected 705 distinct membership_id (Williamson_2b72a collision, assumptions.md A6), found %',
            distinct_count;
    END IF;
END $$;

COMMIT;
