USE cart_operations_analytics;
DELETE FROM rca_investigation_findings
WHERE finding_type = 'STORE';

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
    s.wm_yr_wk,
    'STORE',
    CAST(s.store_key AS CHAR),
    d.store_id,
    s.units_change,
    s.decline_units,
    s.contribution_to_net_decline_pct,
    s.store_growth_pct,
    s.contribution_rank
FROM rca_store_contribution s
JOIN rca_weekly_summary w
    ON w.wm_yr_wk = s.wm_yr_wk
JOIN dim_store d
    ON d.store_key = s.store_key
WHERE w.analysis_status = 'SIGNIFICANT_DECLINE'
  AND s.units_change < 0
  AND s.contribution_rank <= 3;

