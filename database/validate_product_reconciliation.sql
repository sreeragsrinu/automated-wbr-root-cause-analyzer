SELECT
    COUNT(*) AS total_products,
    SUM(units_change) AS net_units_change,
    SUM(units_change < 0) AS declining_products,
    SUM(units_change > 0) AS growing_products,
    SUM(units_change = 0) AS unchanged_products,
    SUM(CASE WHEN units_change < 0 THEN -units_change ELSE 0 END) AS gross_decline_units,
    SUM(CASE WHEN units_change > 0 THEN units_change ELSE 0 END) AS growth_offsets
FROM rca_product_contribution
WHERE wm_yr_wk = 11503;
