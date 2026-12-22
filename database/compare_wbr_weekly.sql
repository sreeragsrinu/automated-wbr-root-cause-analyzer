SELECT
    SUM(NOT (a.week_start_date <=> b.week_start_date)) AS start_date_diff,
    SUM(NOT (a.week_end_date <=> b.week_end_date)) AS end_date_diff,
    SUM(NOT (a.calendar_days <=> b.calendar_days)) AS calendar_days_diff,
    SUM(NOT (a.sales_days <=> b.sales_days)) AS sales_days_diff,
    SUM(NOT (a.week_status <=> b.week_status)) AS status_diff,
    SUM(NOT (a.total_sales_records <=> b.total_sales_records)) AS records_diff,
    SUM(NOT (a.total_units_sold <=> b.total_units_sold)) AS units_diff,
    SUM(NOT (a.estimated_sales_value <=> b.estimated_sales_value)) AS value_diff,
    SUM(NOT (a.average_selling_price <=> b.average_selling_price)) AS avg_price_diff,
    SUM(NOT (a.price_record_coverage_pct <=> b.price_record_coverage_pct)) AS record_coverage_diff,
    SUM(NOT (a.price_unit_coverage_pct <=> b.price_unit_coverage_pct)) AS unit_coverage_diff,
    SUM(NOT (a.active_stores <=> b.active_stores)) AS stores_diff,
    SUM(NOT (a.active_products <=> b.active_products)) AS products_diff,
    SUM(NOT (a.previous_wm_yr_wk <=> b.previous_wm_yr_wk)) AS previous_week_diff,
    SUM(NOT (a.wow_units_change <=> b.wow_units_change)) AS wow_units_diff,
    SUM(NOT (a.wow_units_growth_pct <=> b.wow_units_growth_pct)) AS wow_growth_diff
FROM wbr_weekly_summary a
JOIN wbr_weekly_summary_backup_20261221 b
    ON a.wm_yr_wk = b.wm_yr_wk;
