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
        THEN ROUND(sw.estimated_sales_value / sw.priced_units_sold, 4)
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
SHOW WARNINGS LIMIT 50;

