SELECT
    COUNT(*) AS total_weeks,
    MIN(wm_yr_wk) AS first_week,
    MAX(wm_yr_wk) AS latest_week
FROM rca_weekly_summary;

SELECT
    COUNT(*) AS mismatched_weeks
FROM rca_weekly_summary r
JOIN rca_weekly_analysis a ON a.wm_yr_wk = r.wm_yr_wk
JOIN rca_category_breadth c ON c.wm_yr_wk = r.wm_yr_wk
JOIN rca_store_breadth s ON s.wm_yr_wk = r.wm_yr_wk
JOIN rca_product_breadth p ON p.wm_yr_wk = r.wm_yr_wk
WHERE r.units_change <> a.units_change
   OR r.units_change <> c.net_units_change
   OR r.units_change <> s.net_units_change
   OR r.units_change <> p.net_units_change;

SELECT *
FROM rca_weekly_summary
WHERE wm_yr_wk = 11503;
