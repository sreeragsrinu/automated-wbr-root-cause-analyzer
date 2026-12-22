USE cart_operations_analytics;

UPDATE wbr_category_summary AS c
JOIN wbr_weekly_summary AS w
    ON w.wm_yr_wk = c.wm_yr_wk
JOIN wbr_category_summary AS p
    ON p.wm_yr_wk = w.previous_wm_yr_wk
    AND p.cat_id = c.cat_id
SET
    c.wow_units_change =
        CAST(c.total_units_sold AS SIGNED)
        - CAST(p.total_units_sold AS SIGNED),

    c.wow_units_growth_pct =
        CASE
            WHEN p.total_units_sold = 0 THEN NULL
            ELSE ROUND(
                (
                    CAST(c.total_units_sold AS SIGNED)
                    - CAST(p.total_units_sold AS SIGNED)
                ) / p.total_units_sold * 100, 2
            )
        END,

    c.wow_estimated_sales_value_change =
        c.estimated_sales_value - p.estimated_sales_value,

    c.wow_estimated_sales_value_growth_pct =
        CASE
            WHEN p.estimated_sales_value = 0 THEN NULL
            ELSE ROUND(
                (c.estimated_sales_value - p.estimated_sales_value)
                / p.estimated_sales_value * 100, 2
            )
        END
WHERE w.week_status = 'COMPLETE';