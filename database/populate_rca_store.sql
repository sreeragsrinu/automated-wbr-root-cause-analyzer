USE cart_operations_analytics;
DELETE FROM rca_store_contribution;

INSERT INTO rca_store_contribution (
    wm_yr_wk,
    store_key,
    units_change,
    decline_units,
    contribution_to_net_decline_pct,
    store_growth_pct,
    contribution_rank
)
SELECT
    s.wm_yr_wk,
    s.store_key,
    s.wow_units_change,
    -s.wow_units_change,
    CASE
        WHEN r.units_change < 0 THEN
            ROUND(
                CAST(-s.wow_units_change AS DECIMAL(18,4))
                / CAST(-r.units_change AS DECIMAL(18,4)) * 100,
                2
            )
        ELSE NULL
    END,
    s.wow_units_growth_pct,
    ROW_NUMBER() OVER (
        PARTITION BY s.wm_yr_wk
        ORDER BY s.wow_units_change ASC
    )
FROM wbr_store_summary s
JOIN rca_weekly_analysis r
    ON r.wm_yr_wk = s.wm_yr_wk;

