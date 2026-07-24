-- Top 10 members by spending.
--
-- Business question: which 10 members have spent the most money with us?
-- "Spending" sums transaction_items.line_price, a generated column
-- (quantity * unit_price snapshotted at time of sale -- see 01_schema.sql's file
-- header and assumptions.md S2.4). It is never recomputed from the catalogue price in
-- item_prices, which would silently reprice historical orders every time an item reprices.
--
-- Governing assumption: assumptions.md S2.12 -- spending counts status = 'completed'
-- transactions only. A pending order isn't money spent yet, and a cancelled/refunded
-- order never became money spent; without this filter the leaderboard would shuffle
-- every time someone cancels an order that never completed. The commented-out line
-- below shows the unfiltered variant so the choice is visible, not silently baked in.
--
-- Members are identified by both member_id (surrogate PK, unique) and membership_id
-- (business key, NOT unique -- see 01_schema.sql / assumptions.md A6 / S2.1): two
-- members can legitimately share a membership_id, so member_id is what actually
-- disambiguates a row on this leaderboard.
--
-- How to run:
--   docker exec -e PGPASSWORD=sales_admin_dev_only <container> \
--     psql -U sales_admin -d sales -f /path/to/this/file.sql
--   -- or, from a psql session already connected to the `sales` database:
--   \i section2_database/queries/01_top_10_members_by_spending.sql

SELECT
    m.member_id,
    m.membership_id,
    m.first_name,
    m.last_name,
    SUM(ti.line_price) AS total_spent
FROM members m
JOIN transactions t
    ON t.member_id = m.member_id
JOIN transaction_items ti
    ON ti.transaction_id = t.transaction_id
WHERE t.status = 'completed'                 -- S2.12: completed spend only
-- -- Unfiltered variant (all statuses, including pending/cancelled/refunded):
-- -- drop the WHERE clause above entirely.
GROUP BY m.member_id, m.membership_id, m.first_name, m.last_name
ORDER BY total_spent DESC
LIMIT 10;
