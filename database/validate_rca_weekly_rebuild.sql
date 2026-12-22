USE cart_operations_analytics;

WITH ranked_weeks AS (
    SELECT
        wow_units_growth_pct,
        NTILE(10) OVER (ORDER BY wow_units_growth_pct) AS growth_decile
    FROM wbr_weekly_summary
    WHERE previous_wm_yr_wk IS NOT NULL
      AND sales_days = 7
      AND wow_units_growth_pct IS NOT NULL
),
threshold AS (
    SELECT ROUND(MAX(wow_units_growth_pct), 2) AS threshold_pct
    FROM ranked_weeks
    WHERE growth_decile = 1
),
expected AS (
    SELECT
        c.wm_yr_wk,
        c.previous_wm_yr_wk,
        c.total_units_sold AS current_units,
        p.total_units_sold AS previous_units,
        CAST(c.total_units_sold AS SIGNED)
            - CAST(p.total_units_sold AS SIGNED) AS units_change,
        c.wow_units_growth_pct AS units_growth_pct,
        c.estimated_sales_value AS current_estimated_value,
        p.estimated_sales_value AS previous_estimated_value,
        ROUND(c.estimated_sales_value - p.estimated_sales_value, 2)
            AS estimated_value_change,
        ROUND(
            (c.estimated_sales_value - p.estimated_sales_value)
            / NULLIF(p.estimated_sales_value, 0) * 100, 2
        ) AS estimated_value_growth_pct,
        CASE
            WHEN c.wow_units_growth_pct <= t.threshold_pct
                THEN 'SIGNIFICANT_DECLINE'
            WHEN c.wow_units_growth_pct < 0
                THEN 'DECLINE'
            ELSE 'STABLE_OR_GROWTH'
        END AS analysis_status
    FROM wbr_weekly_summary c
    JOIN wbr_weekly_summary p
        ON p.wm_yr_wk = c.previous_wm_yr_wk
    CROSS JOIN threshold t
    WHERE c.previous_wm_yr_wk IS NOT NULL
      AND c.sales_days = 7
      AND p.sales_days = 7
)
SELECT
    (SELECT threshold_pct FROM threshold) AS calculated_threshold,
    COUNT(*) AS expected_weeks,
    SUM(
        CASE WHEN a.wm_yr_wk IS NULL
          OR NOT (a.previous_wm_yr_wk <=> e.previous_wm_yr_wk)
          OR NOT (a.current_units <=> e.current_units)
          OR NOT (a.previous_units <=> e.previous_units)
          OR NOT (a.units_change <=> e.units_change)
          OR NOT (a.units_growth_pct <=> e.units_growth_pct)
          OR NOT (a.current_estimated_value <=> e.current_estimated_value)
          OR NOT (a.previous_estimated_value <=> e.previous_estimated_value)
          OR NOT (a.estimated_value_change <=> e.estimated_value_change)
          OR NOT (a.estimated_value_growth_pct <=> e.estimated_value_growth_pct)
          OR NOT (a.analysis_status <=> e.analysis_status)
        THEN 1 ELSE 0 END
    ) AS mismatched_weeks
FROM expected e
LEFT JOIN rca_weekly_analysis a
    ON a.wm_yr_wk = e.wm_yr_wk;
