SELECT
    COUNT(*) AS total_weeks,
    SUM(total_stores) AS store_week_records,
    SUM(net_units_change) AS cumulative_net_change
FROM rca_store_breadth;

SELECT *
FROM rca_store_breadth
WHERE wm_yr_wk = 11503;
