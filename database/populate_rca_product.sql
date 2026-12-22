USE cart_operations_analytics;
DELETE FROM rca_product_contribution;

INSERT INTO rca_product_contribution (
    wm_yr_wk,
    product_key,
    units_change,
    decline_units,
    contribution_to_net_decline_pct,
    product_growth_pct,
    contribution_rank
)
SELECT
    p.wm_yr_wk,
    p.product_key,
    p.wow_units_change,
    -p.wow_units_change,
    CASE
        WHEN r.units_change < 0 THEN
            ROUND(
                CAST(-p.wow_units_change AS DECIMAL(18,4))
                / CAST(-r.units_change AS DECIMAL(18,4)) * 100,
                4
            )
        ELSE NULL
    END,
    p.wow_units_growth_pct,
    ROW_NUMBER() OVER (
        PARTITION BY p.wm_yr_wk
        ORDER BY p.wow_units_change ASC
    )
FROM wbr_product_summary p
JOIN rca_weekly_analysis r
    ON r.wm_yr_wk = p.wm_yr_wk;

