CREATE OR REPLACE VIEW v_rca_investigation_summary AS
SELECT
    w.wm_yr_wk,
    w.previous_wm_yr_wk,
    w.units_change,
    w.units_growth_pct,
    w.estimated_value_change,
    w.analysis_status,

    w.declining_categories,
    w.declining_category_pct,
    w.declining_stores,
    w.declining_store_pct,
    w.declining_products,
    w.declining_product_pct,

    c.category_findings,
    s.store_findings,
    p.product_findings

FROM rca_weekly_summary w

LEFT JOIN (
    SELECT
        wm_yr_wk,
        GROUP_CONCAT(
            CONCAT(entity_name, ': ', decline_units,
                   ' units (', contribution_pct, '%)')
            ORDER BY contribution_rank SEPARATOR '; '
        ) AS category_findings
    FROM rca_investigation_findings
    WHERE finding_type = 'CATEGORY'
    GROUP BY wm_yr_wk
) c ON c.wm_yr_wk = w.wm_yr_wk

LEFT JOIN (
    SELECT
        wm_yr_wk,
        GROUP_CONCAT(
            CONCAT(entity_name, ': ', decline_units,
                   ' units (', contribution_pct, '%)')
            ORDER BY contribution_rank SEPARATOR '; '
        ) AS store_findings
    FROM rca_investigation_findings
    WHERE finding_type = 'STORE'
    GROUP BY wm_yr_wk
) s ON s.wm_yr_wk = w.wm_yr_wk

LEFT JOIN (
    SELECT
        wm_yr_wk,
        GROUP_CONCAT(
            CONCAT(entity_name, ': ', decline_units,
                   ' units (', contribution_pct, '%)')
            ORDER BY contribution_rank SEPARATOR '; '
        ) AS product_findings
    FROM rca_investigation_findings
    WHERE finding_type = 'PRODUCT'
    GROUP BY wm_yr_wk
) p ON p.wm_yr_wk = w.wm_yr_wk

WHERE w.analysis_status = 'SIGNIFICANT_DECLINE';
