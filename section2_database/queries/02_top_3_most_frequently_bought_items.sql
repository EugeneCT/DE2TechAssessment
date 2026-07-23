-- Top 3 most frequently bought items.
--
-- Business question: which 3 items do members buy most often?
-- "Frequently bought" is ambiguous between (a) total units sold and (b) how many
-- separate orders included the item at all -- a single bulk order of 50 units and 50
-- separate 1-unit orders both move volume, but they are not the same buying pattern.
--
-- Governing assumption: assumptions.md S2.8 -- the primary reading is units sold
-- (SUM(quantity)), used for the ranking/ORDER BY. Both measures are reported side by
-- side rather than picking one silently:
--   units_sold          = SUM(quantity)                       -- total volume
--   order_count         = COUNT(DISTINCT transaction_id)      -- how many distinct
--                                                                 orders touched it
-- These two can and do rank differently (e.g. one item bought in a few large orders
-- vs. another bought in many small ones); showing both retires the ambiguity instead
-- of hiding it behind a single number.
--
-- transaction_id is included in transaction_items regardless of the owning
-- transaction's status -- "bought" here means "appears on a line item", matching the
-- brief's plain reading of "frequently bought items" (not scoped to completed sales
-- the way spending is in query 01 / assumptions.md S2.12).
--
-- How to run:
--   docker exec -e PGPASSWORD=sales_admin_dev_only <container> \
--     psql -U sales_admin -d sales -f /path/to/this/file.sql
--   -- or, from a psql session already connected to the `sales` database:
--   \i section2_database/queries/02_top_3_most_frequently_bought_items.sql

SELECT
    i.item_id,
    i.sku,
    i.item_name,
    SUM(ti.quantity)                       AS units_sold,
    COUNT(DISTINCT ti.transaction_id)      AS order_count
FROM transaction_items ti
JOIN items i
    ON i.item_id = ti.item_id
GROUP BY i.item_id, i.sku, i.item_name
ORDER BY units_sold DESC
LIMIT 3;
