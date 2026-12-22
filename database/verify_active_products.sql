SELECT
    d.wm_yr_wk,
    COUNT(DISTINCT CASE
        WHEN f.units_sold > 0 THEN f.product_key
    END) AS calculated_active_products,
    b.active_products AS original_active_products
FROM fact_sales f
JOIN dim_date d
    ON f.date_key = d.date_key
JOIN wbr_weekly_summary_backup_20261221 b
    ON d.wm_yr_wk = b.wm_yr_wk
GROUP BY d.wm_yr_wk, b.active_products
ORDER BY d.wm_yr_wk
LIMIT 10;
