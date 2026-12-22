USE cart_operations_analytics;
DELETE FROM rca_category_contribution;

INSERT INTO rca_category_contribution (
    wm_yr_wk,
    cat_id,
    units_change,
    decline_units,
    contribution_to_net_decline_pct,
    category_growth_pct,
    contribution_rank
)
SELECT
    c.wm_yr_wk,
    c.cat_id,
    c.wow_units_change,
    -c.wow_units_change,
    CASE
        WHEN r.units_change < 0 THEN
            ROUND(
                CAST(-c.wow_units_change AS DECIMAL(18,4))
                / CAST(-r.units_change AS DECIMAL(18,4)) * 100,
                2
            )
        ELSE NULL
    END,
    c.wow_units_growth_pct,
    ROW_NUMBER() OVER (
        PARTITION BY c.wm_yr_wk
        ORDER BY c.wow_units_change ASC
    )
FROM wbr_category_summary c
JOIN rca_weekly_analysis r
    ON r.wm_yr_wk = c.wm_yr_wk;

