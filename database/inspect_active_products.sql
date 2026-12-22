SELECT
    a.wm_yr_wk,
    a.active_products AS rebuilt_active_products,
    b.active_products AS original_active_products
FROM wbr_weekly_summary a
JOIN wbr_weekly_summary_backup_20261221 b
    ON a.wm_yr_wk = b.wm_yr_wk
ORDER BY a.wm_yr_wk
LIMIT 10;
