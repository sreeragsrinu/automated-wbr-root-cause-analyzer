USE cart_operations_analytics;
DELETE FROM rca_investigation_findings
WHERE finding_type = 'PRODUCT';

INSERT INTO rca_investigation_findings (
    wm_yr_wk,
    finding_type,
    entity_key,
    entity_name,
    units_change,
    decline_units,
    contribution_pct,
    growth_pct,
    contribution_rank
)
SELECT
    p.wm_yr_wk,
    'PRODUCT',
    CAST(p.product_key AS CHAR),
    d.item_id,
    p.units_change,
    p.decline_units,
    p.contribution_to_net_decline_pct,
    p.product_growth_pct,
    p.contribution_rank
FROM rca_product_contribution p
JOIN rca_weekly_summary w
    ON w.wm_yr_wk = p.wm_yr_wk
JOIN dim_product d
    ON d.product_key = p.product_key
WHERE w.analysis_status = 'SIGNIFICANT_DECLINE'
  AND p.units_change < 0
  AND p.contribution_rank <= 5;

