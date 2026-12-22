USE cart_operations_analytics;
DELETE FROM rca_category_breadth;

INSERT INTO rca_category_breadth (
    wm_yr_wk,
    total_categories,
    declining_categories,
    growing_categories,
    unchanged_categories,
    gross_decline_units,
    growth_offsets,
    net_units_change,
    declining_category_pct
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
FROM rca_category_contribution
GROUP BY wm_yr_wk;

