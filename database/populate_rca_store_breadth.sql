USE cart_operations_analytics;
DELETE FROM rca_store_breadth;

INSERT INTO rca_store_breadth (
    wm_yr_wk,
    total_stores,
    declining_stores,
    growing_stores,
    unchanged_stores,
    gross_decline_units,
    growth_offsets,
    net_units_change,
    declining_store_pct
)
SELECT
    wm_yr_wk,
    COUNT(*),
    SUM(units_change < 0),
    SUM(units_change > 0),
    SUM(units_change = 0),
    SUM(CASE WHEN units_change < 0 THEN -units_change ELSE 0 END),
    SUM(CASE WHEN units_change > 0 THEN units_change ELSE 0 END),
    SUM(units_change),
    ROUND(SUM(units_change < 0) / COUNT(*) * 100, 2)
FROM rca_store_contribution
GROUP BY wm_yr_wk;

