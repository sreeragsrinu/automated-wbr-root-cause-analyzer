START TRANSACTION;

DELETE FROM wbr_weekly_summary;

INSERT INTO wbr_weekly_summary (
    wm_yr_wk,
    week_start_date,
    week_end_date,
    calendar_days,
    sales_days,
    week_status,
    total_sales_records,
    total_units_sold,
    priced_sales_records,
    unpriced_sales_records,
    priced_units_sold,
    unpriced_units_sold,
    estimated_sales_value,
    average_selling_price,
    price_record_coverage_pct,
    price_unit_coverage_pct,
    active_stores,
    active_products
)
SELECT
    sw.wm_yr_wk,
    cw.week_start_date,
    cw.week_end_date,
    cw.calendar_days,
    sw.sales_days,

    CASE
        WHEN sw.sales_days = cw.calendar_days THEN 'COMPLETE'
        ELSE 'INCOMPLETE'
    END,

    sw.total_sales_records,
    sw.total_units_sold,
    sw.priced_sales_records,
    sw.total_sales_records - sw.priced_sales_records,
    sw.priced_units_sold,
    sw.total_units_sold - sw.priced_units_sold,
    sw.estimated_sales_value,

    CASE
        WHEN sw.priced_units_sold > 0
        THEN sw.estimated_sales_value / sw.priced_units_sold
        ELSE NULL
    END,

    ROUND(
        sw.priced_sales_records * 100.0 /
        NULLIF(sw.total_sales_records, 0),
        2
    ),

    ROUND(
        sw.priced_units_sold * 100.0 /
        NULLIF(sw.total_units_sold, 0),
        2
    ),

    sw.active_stores,
    sw.active_products

FROM (
    SELECT
        d.wm_yr_wk,
        COUNT(*) AS total_sales_records,
        SUM(f.units_sold) AS total_units_sold,

        COUNT(pr.sell_price) AS priced_sales_records,

        SUM(
            CASE
                WHEN pr.sell_price IS NOT NULL
                THEN f.units_sold
                ELSE 0
            END
        ) AS priced_units_sold,

        SUM(
            CASE
                WHEN pr.sell_price IS NOT NULL
                THEN f.units_sold * pr.sell_price
                ELSE 0
            END
        ) AS estimated_sales_value,

        COUNT(DISTINCT f.date_key) AS sales_days,
        COUNT(DISTINCT f.store_key) AS active_stores,
        COUNT(DISTINCT CASE WHEN f.units_sold > 0 THEN f.product_key END) AS active_products

    FROM fact_sales f
    INNER JOIN dim_date d
        ON d.date_key = f.date_key

    LEFT JOIN fact_prices pr
        ON pr.store_key = f.store_key
        AND pr.product_key = f.product_key
        AND pr.wm_yr_wk = d.wm_yr_wk

    GROUP BY d.wm_yr_wk
) sw

INNER JOIN (
    SELECT
        wm_yr_wk,
        MIN(calendar_date) AS week_start_date,
        MAX(calendar_date) AS week_end_date,
        COUNT(*) AS calendar_days
    FROM dim_date
    GROUP BY wm_yr_wk
) cw
    ON cw.wm_yr_wk = sw.wm_yr_wk;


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


-- Validation 1: weekly row count and status
SELECT
    COUNT(*) AS total_weeks,
    SUM(week_status = 'COMPLETE') AS complete_weeks,
    SUM(week_status = 'INCOMPLETE') AS incomplete_weeks
FROM wbr_weekly_summary;


-- Validation 2: reconciliation with fact_sales
SELECT
    (SELECT COUNT(*) FROM fact_sales) AS fact_sales_records,
    (SELECT SUM(total_sales_records) FROM wbr_weekly_summary)
        AS wbr_sales_records,

    (SELECT SUM(units_sold) FROM fact_sales) AS fact_units,
    (SELECT SUM(total_units_sold) FROM wbr_weekly_summary)
        AS wbr_units;


-- Validation 3: week-over-week coverage
SELECT
    COUNT(*) AS total_weeks,
    SUM(previous_wm_yr_wk IS NOT NULL) AS weeks_with_wow,
    SUM(previous_wm_yr_wk IS NULL) AS weeks_without_wow
FROM wbr_weekly_summary;


-- Validation 4: latest weekly records
SELECT
    wm_yr_wk,
    week_start_date,
    week_end_date,
    week_status,
    total_units_sold,
    wow_units_change,
    wow_units_growth_pct
FROM wbr_weekly_summary
ORDER BY wm_yr_wk DESC
LIMIT 5;

