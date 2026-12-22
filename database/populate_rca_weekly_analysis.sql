USE cart_operations_analytics;
-- Step 1: Calculate and store the bottom-decile threshold.
INSERT INTO rca_config (
    config_key,
    numeric_value,
    description
)
WITH ranked_weeks AS (
    SELECT
        wow_units_growth_pct,
        NTILE(10) OVER (
            ORDER BY wow_units_growth_pct
        ) AS growth_decile
    FROM wbr_weekly_summary
    WHERE previous_wm_yr_wk IS NOT NULL
      AND sales_days = 7
      AND wow_units_growth_pct IS NOT NULL
),
threshold AS (
    SELECT
        ROUND(MAX(wow_units_growth_pct), 2) AS threshold_pct
    FROM ranked_weeks
    WHERE growth_decile = 1
)
SELECT
    'significant_decline_pct',
    threshold_pct,
    'Bottom 10 percent of historical comparable weekly unit growth rates'
FROM threshold
ON DUPLICATE KEY UPDATE
    numeric_value = VALUES(numeric_value),
    description = VALUES(description);

-- Step 2: Clear the previous RCA analysis inside the transaction.
DELETE FROM rca_weekly_analysis;

-- Step 3: Rebuild weekly RCA analysis.
INSERT INTO rca_weekly_analysis (
    wm_yr_wk,
    previous_wm_yr_wk,
    analysis_date,
    current_units,
    previous_units,
    units_change,
    units_growth_pct,
    current_estimated_value,
    previous_estimated_value,
    estimated_value_change,
    estimated_value_growth_pct,
    analysis_status
)
SELECT
    c.wm_yr_wk,
    c.previous_wm_yr_wk,
    CURRENT_DATE(),
    c.total_units_sold,
    p.total_units_sold,
    CAST(c.total_units_sold AS SIGNED)
        - CAST(p.total_units_sold AS SIGNED),
    c.wow_units_growth_pct,
    c.estimated_sales_value,
    p.estimated_sales_value,
    ROUND(
        c.estimated_sales_value - p.estimated_sales_value,
        2
    ),
    ROUND(
        (
            c.estimated_sales_value - p.estimated_sales_value
        ) / NULLIF(p.estimated_sales_value, 0) * 100,
        2
    ),
    CASE
        WHEN c.wow_units_growth_pct <= cfg.numeric_value
            THEN 'SIGNIFICANT_DECLINE'
        WHEN c.wow_units_growth_pct < 0
            THEN 'DECLINE'
        ELSE 'STABLE_OR_GROWTH'
    END
FROM wbr_weekly_summary c
JOIN wbr_weekly_summary p
    ON p.wm_yr_wk = c.previous_wm_yr_wk
CROSS JOIN rca_config cfg
WHERE cfg.config_key = 'significant_decline_pct'
  AND c.previous_wm_yr_wk IS NOT NULL
  AND c.sales_days = 7
  AND p.sales_days = 7;

