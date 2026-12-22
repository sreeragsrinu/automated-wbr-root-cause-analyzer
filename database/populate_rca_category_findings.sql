USE cart_operations_analytics;
DELETE FROM rca_investigation_findings
WHERE finding_type = 'CATEGORY';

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
    c.wm_yr_wk,
    'CATEGORY',
    c.cat_id,
    c.cat_id,
    c.units_change,
    c.decline_units,
    c.contribution_to_net_decline_pct,
    c.category_growth_pct,
    c.contribution_rank
FROM rca_category_contribution c
JOIN rca_weekly_summary w
    ON w.wm_yr_wk = c.wm_yr_wk
WHERE w.analysis_status = 'SIGNIFICANT_DECLINE'
  AND c.units_change < 0
  AND c.contribution_rank <= 3;

