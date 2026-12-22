USE cart_operations_analytics;
DELETE FROM rca_weekly_summary;

INSERT INTO rca_weekly_summary (
    wm_yr_wk,
    previous_wm_yr_wk,
    current_units,
    previous_units,
    units_change,
    units_growth_pct,
    current_estimated_value,
    estimated_value_change,
    estimated_value_growth_pct,
    analysis_status,
    total_categories,
    declining_categories,
    declining_category_pct,
    total_stores,
    declining_stores,
    declining_store_pct,
    total_products,
    declining_products,
    declining_product_pct
)
SELECT
    a.wm_yr_wk,
    a.previous_wm_yr_wk,
    a.current_units,
    a.previous_units,
    a.units_change,
    a.units_growth_pct,
    a.current_estimated_value,
    a.estimated_value_change,
    a.estimated_value_growth_pct,
    a.analysis_status,
    c.total_categories,
    c.declining_categories,
    c.declining_category_pct,
    s.total_stores,
    s.declining_stores,
    s.declining_store_pct,
    p.total_products,
    p.declining_products,
    p.declining_product_pct
FROM rca_weekly_analysis a
JOIN rca_category_breadth c
    ON c.wm_yr_wk = a.wm_yr_wk
JOIN rca_store_breadth s
    ON s.wm_yr_wk = a.wm_yr_wk
JOIN rca_product_breadth p
    ON p.wm_yr_wk = a.wm_yr_wk;

