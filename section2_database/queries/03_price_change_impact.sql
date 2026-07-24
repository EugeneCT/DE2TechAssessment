-- Price-change impact on demand.
--
-- Beyond the brief's two required queries. Included because it is the question the
-- schema could not answer before item_prices existed: with a single mutable cost
-- column, the previous price is destroyed on write, so "what happened when we changed
-- the price?" has no data behind it.
--
-- For each price change (every interval with a bounded lower edge, i.e. not an item's
-- first price), compare units sold in the 90 days before the change against the 90
-- days after. Only completed transactions count as demand, consistent with
-- assumptions.md S2.12.
WITH changes AS (
    SELECT
        p.item_id,
        lower(p.valid_period) AS changed_at,
        p.unit_price          AS new_price,
        lag(p.unit_price) OVER (PARTITION BY p.item_id ORDER BY lower(p.valid_period)
                                NULLS FIRST) AS old_price
    FROM item_prices p
),
bounded AS (
    SELECT * FROM changes WHERE changed_at IS NOT NULL AND old_price IS NOT NULL
),
windowed AS (
    SELECT
        b.item_id,
        b.changed_at,
        b.old_price,
        b.new_price,
        SUM(ti.quantity) FILTER (
            WHERE t.transacted_at >= b.changed_at - interval '90 days'
              AND t.transacted_at <  b.changed_at) AS units_before,
        SUM(ti.quantity) FILTER (
            WHERE t.transacted_at >= b.changed_at
              AND t.transacted_at <  b.changed_at + interval '90 days') AS units_after
    FROM bounded b
    JOIN transaction_items ti ON ti.item_id = b.item_id
    JOIN transactions t ON t.transaction_id = ti.transaction_id
                       AND t.status = 'completed'
    GROUP BY b.item_id, b.changed_at, b.old_price, b.new_price
)
SELECT
    w.item_id,
    i.sku,
    i.item_name,
    w.old_price,
    w.new_price,
    round(100.0 * (w.new_price - w.old_price) / w.old_price, 1) AS price_change_pct,
    w.units_before,
    w.units_after,
    CASE WHEN w.units_before > 0
         THEN round(100.0 * (w.units_after - w.units_before) / w.units_before, 1)
    END AS units_change_pct
FROM windowed w
JOIN items i ON i.item_id = w.item_id
WHERE w.units_before IS NOT NULL AND w.units_after IS NOT NULL
-- Ranked by the demand response, not the price-change magnitude: "impact on demand"
-- means how much units moved. price_change_pct is nearly useless as a sort key here
-- because the synthetic seed draws each reprice from a small fixed set of
-- multipliers, so most of the 300 changes share one of only 4 distinct percentages.
ORDER BY abs(CASE WHEN w.units_before > 0
                  THEN 100.0 * (w.units_after - w.units_before) / w.units_before
             END) DESC NULLS LAST, w.item_id
LIMIT 20;
