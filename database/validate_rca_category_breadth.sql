SELECT
    COUNT(*) AS total_weeks,
    SUM(total_categories) AS category_week_records,
    SUM(net_units_change) AS cumulative_net_change
FROM rca_category_breadth;

SELECT *
FROM rca_category_breadth
WHERE wm_yr_wk = 11503;
