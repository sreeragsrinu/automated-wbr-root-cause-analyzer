UPDATE wbr_weekly_summary current_week
INNER JOIN wbr_weekly_summary previous_week
    ON DATEDIFF(
        current_week.week_start_date,
        previous_week.week_end_date
    ) = 1
SET
    current_week.previous_wm_yr_wk = previous_week.wm_yr_wk,
    current_week.wow_units_change =
        CAST(current_week.total_units_sold AS SIGNED)
        - CAST(previous_week.total_units_sold AS SIGNED),
    current_week.wow_units_growth_pct =
        ROUND(
            (
                CAST(current_week.total_units_sold AS SIGNED)
                - CAST(previous_week.total_units_sold AS SIGNED)
            ) * 100.0 /
            NULLIF(previous_week.total_units_sold, 0),
            2
        ),
    current_week.wow_estimated_sales_value_change =
        current_week.estimated_sales_value
        - previous_week.estimated_sales_value,
    current_week.wow_estimated_sales_value_growth_pct =
        ROUND(
            (
                current_week.estimated_sales_value
                - previous_week.estimated_sales_value
            ) * 100.0 /
            NULLIF(previous_week.estimated_sales_value, 0),
            2
        )
WHERE
    current_week.week_status = 'COMPLETE'
    AND previous_week.week_status = 'COMPLETE';

COMMIT;

SELECT
    COUNT(*) AS total_weeks,
    SUM(week_status = 'COMPLETE') AS complete_weeks,
    SUM(week_status = 'INCOMPLETE') AS incomplete_weeks
FROM wbr_weekly_summary;

SELECT
    (SELECT COUNT(*) FROM fact_sales) AS fact_sales_records,
    (SELECT SUM(total_sales_records) FROM wbr_weekly_summary) AS wbr_sales_records,
    (SELECT SUM(units_sold) FROM fact_sales) AS fact_units,
    (SELECT SUM(total_units_sold) FROM wbr_weekly_summary) AS wbr_units;

SELECT
    COUNT(*) AS total_weeks,
    SUM(previous_wm_yr_wk IS NOT NULL) AS weeks_with_wow,
    SUM(previous_wm_yr_wk IS NULL) AS weeks_without_wow
FROM wbr_weekly_summary;
