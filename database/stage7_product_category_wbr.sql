USE cart_operations_analytics;

/* =====================================================
   STAGE 7: PRODUCT AND CATEGORY WBR SUMMARIES
   ===================================================== */


/* -----------------------------------------------------
   1. CREATE PRODUCT SUMMARY TABLE
   ----------------------------------------------------- */

CREATE TABLE IF NOT EXISTS wbr_product_summary (
    wm_yr_wk SMALLINT UNSIGNED NOT NULL,
    product_key SMALLINT UNSIGNED NOT NULL,
    total_sales_records BIGINT UNSIGNED NOT NULL DEFAULT 0,
    total_units_sold BIGINT UNSIGNED NOT NULL DEFAULT 0,
    priced_sales_records BIGINT UNSIGNED NOT NULL DEFAULT 0,
    unpriced_sales_records BIGINT UNSIGNED NOT NULL DEFAULT 0,
    priced_units_sold BIGINT UNSIGNED NOT NULL DEFAULT 0,
    unpriced_units_sold BIGINT UNSIGNED NOT NULL DEFAULT 0,
    estimated_sales_value DECIMAL(18,2) NOT NULL DEFAULT 0,
    average_selling_price DECIMAL(12,4),
    price_record_coverage_pct DECIMAL(6,2),
    price_unit_coverage_pct DECIMAL(6,2),
    active_stores TINYINT UNSIGNED NOT NULL DEFAULT 0,
    previous_wm_yr_wk SMALLINT UNSIGNED,
    wow_units_change BIGINT,
    wow_units_growth_pct DECIMAL(9,2),
    wow_estimated_sales_value_change DECIMAL(18,2),
    wow_estimated_sales_value_growth_pct DECIMAL(9,2),

    PRIMARY KEY (wm_yr_wk, product_key),
    KEY idx_wbr_product_week (product_key, wm_yr_wk),

    CONSTRAINT fk_wbr_product_week
        FOREIGN KEY (wm_yr_wk)
        REFERENCES dim_week(wm_yr_wk),

    CONSTRAINT fk_wbr_product_dim
        FOREIGN KEY (product_key)
        REFERENCES dim_product(product_key)
) ENGINE=InnoDB;


/* -----------------------------------------------------
   2. CREATE CATEGORY SUMMARY TABLE
   ----------------------------------------------------- */

CREATE TABLE IF NOT EXISTS wbr_category_summary (
    wm_yr_wk SMALLINT UNSIGNED NOT NULL,
    cat_id VARCHAR(20) NOT NULL,
    total_sales_records BIGINT UNSIGNED NOT NULL DEFAULT 0,
    total_units_sold BIGINT UNSIGNED NOT NULL DEFAULT 0,
    priced_sales_records BIGINT UNSIGNED NOT NULL DEFAULT 0,
    unpriced_sales_records BIGINT UNSIGNED NOT NULL DEFAULT 0,
    priced_units_sold BIGINT UNSIGNED NOT NULL DEFAULT 0,
    unpriced_units_sold BIGINT UNSIGNED NOT NULL DEFAULT 0,
    estimated_sales_value DECIMAL(18,2) NOT NULL DEFAULT 0,
    average_selling_price DECIMAL(12,4),
    price_record_coverage_pct DECIMAL(6,2),
    price_unit_coverage_pct DECIMAL(6,2),
    active_stores TINYINT UNSIGNED NOT NULL DEFAULT 0,
    active_products SMALLINT UNSIGNED NOT NULL DEFAULT 0,
    previous_wm_yr_wk SMALLINT UNSIGNED,
    wow_units_change BIGINT,
    wow_units_growth_pct DECIMAL(9,2),
    wow_estimated_sales_value_change DECIMAL(18,2),
    wow_estimated_sales_value_growth_pct DECIMAL(9,2),

    PRIMARY KEY (wm_yr_wk, cat_id),
    KEY idx_wbr_category_week (cat_id, wm_yr_wk),

    CONSTRAINT fk_wbr_category_week
        FOREIGN KEY (wm_yr_wk)
        REFERENCES dim_week(wm_yr_wk)
) ENGINE=InnoDB;


/* -----------------------------------------------------
   3. CLEAR PREVIOUS PRODUCT AND CATEGORY RESULTS
   ----------------------------------------------------- */

START TRANSACTION;

DELETE FROM wbr_product_summary;
DELETE FROM wbr_category_summary;


/* -----------------------------------------------------
   4. POPULATE PRODUCT SUMMARY
   ----------------------------------------------------- */

INSERT INTO wbr_product_summary (
    wm_yr_wk,
    product_key,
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
    active_stores
)

SELECT
    d.wm_yr_wk,
    f.product_key,

    COUNT(*),
    SUM(f.units_sold),

    SUM(pr.sell_price IS NOT NULL),
    SUM(pr.sell_price IS NULL),

    SUM(
        CASE WHEN pr.sell_price IS NOT NULL
        THEN f.units_sold ELSE 0 END
    ),

    SUM(
        CASE WHEN pr.sell_price IS NULL
        THEN f.units_sold ELSE 0 END
    ),

    ROUND(
        SUM(
            CASE WHEN pr.sell_price IS NOT NULL
            THEN f.units_sold * pr.sell_price ELSE 0 END
        ), 2
    ),

    ROUND(
        SUM(
            CASE WHEN pr.sell_price IS NOT NULL
            THEN f.units_sold * pr.sell_price ELSE 0 END
        )
        /
        NULLIF(
            SUM(
                CASE WHEN pr.sell_price IS NOT NULL
                THEN f.units_sold ELSE 0 END
            ), 0
        ), 4
    ),

    ROUND(
        100.0 * SUM(pr.sell_price IS NOT NULL) / COUNT(*), 2
    ),

    ROUND(
        100.0 * SUM(
            CASE WHEN pr.sell_price IS NOT NULL
            THEN f.units_sold ELSE 0 END
        )
        / NULLIF(SUM(f.units_sold), 0), 2
    ),

    COUNT(DISTINCT CASE
        WHEN f.units_sold > 0 THEN f.store_key
    END)

FROM fact_sales f

INNER JOIN dim_date d
    ON d.date_key = f.date_key

LEFT JOIN fact_prices pr
    ON pr.store_key = f.store_key
    AND pr.product_key = f.product_key
    AND pr.wm_yr_wk = d.wm_yr_wk

GROUP BY
    d.wm_yr_wk,
    f.product_key;


/* -----------------------------------------------------
   5. POPULATE CATEGORY SUMMARY
   ----------------------------------------------------- */

INSERT INTO wbr_category_summary (
    wm_yr_wk,
    cat_id,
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
    d.wm_yr_wk,
    p.cat_id,

    COUNT(*),
    SUM(f.units_sold),

    SUM(pr.sell_price IS NOT NULL),
    SUM(pr.sell_price IS NULL),

    SUM(
        CASE WHEN pr.sell_price IS NOT NULL
        THEN f.units_sold ELSE 0 END
    ),

    SUM(
        CASE WHEN pr.sell_price IS NULL
        THEN f.units_sold ELSE 0 END
    ),

    ROUND(
        SUM(
            CASE WHEN pr.sell_price IS NOT NULL
            THEN f.units_sold * pr.sell_price ELSE 0 END
        ), 2
    ),

    ROUND(
        SUM(
            CASE WHEN pr.sell_price IS NOT NULL
            THEN f.units_sold * pr.sell_price ELSE 0 END
        )
        /
        NULLIF(
            SUM(
                CASE WHEN pr.sell_price IS NOT NULL
                THEN f.units_sold ELSE 0 END
            ), 0
        ), 4
    ),

    ROUND(
        100.0 * SUM(pr.sell_price IS NOT NULL) / COUNT(*), 2
    ),

    ROUND(
        100.0 * SUM(
            CASE WHEN pr.sell_price IS NOT NULL
            THEN f.units_sold ELSE 0 END
        )
        / NULLIF(SUM(f.units_sold), 0), 2
    ),

    COUNT(DISTINCT CASE
        WHEN f.units_sold > 0 THEN f.store_key
    END),

    COUNT(DISTINCT CASE
        WHEN f.units_sold > 0 THEN f.product_key
    END)

FROM fact_sales f

INNER JOIN dim_date d
    ON d.date_key = f.date_key

INNER JOIN dim_product p
    ON p.product_key = f.product_key

LEFT JOIN fact_prices pr
    ON pr.store_key = f.store_key
    AND pr.product_key = f.product_key
    AND pr.wm_yr_wk = d.wm_yr_wk

GROUP BY
    d.wm_yr_wk,
    p.cat_id;


/* -----------------------------------------------------
   6. PRODUCT WEEK-OVER-WEEK COMPARISON
   ----------------------------------------------------- */

UPDATE wbr_product_summary c

INNER JOIN wbr_weekly_summary cw
    ON cw.wm_yr_wk = c.wm_yr_wk

INNER JOIN wbr_weekly_summary pw
    ON DATEDIFF(cw.week_start_date, pw.week_end_date) = 1
    AND cw.week_status = 'COMPLETE'
    AND pw.week_status = 'COMPLETE'

INNER JOIN wbr_product_summary p
    ON p.wm_yr_wk = pw.wm_yr_wk
    AND p.product_key = c.product_key

SET
    c.previous_wm_yr_wk = p.wm_yr_wk,

    c.wow_units_change =
        CAST(c.total_units_sold AS SIGNED)
        - CAST(p.total_units_sold AS SIGNED),

    c.wow_units_growth_pct =
        ROUND(
            (
                CAST(c.total_units_sold AS SIGNED)
                - CAST(p.total_units_sold AS SIGNED)
            ) * 100.0
            / NULLIF(p.total_units_sold, 0), 2
        ),

    c.wow_estimated_sales_value_change =
        ROUND(
            c.estimated_sales_value
            - p.estimated_sales_value, 2
        ),

    c.wow_estimated_sales_value_growth_pct =
        ROUND(
            (
                c.estimated_sales_value
                - p.estimated_sales_value
            ) * 100.0
            / NULLIF(p.estimated_sales_value, 0), 2
        );


/* -----------------------------------------------------
   7. CATEGORY WEEK-OVER-WEEK COMPARISON
   ----------------------------------------------------- */

UPDATE wbr_category_summary c

INNER JOIN wbr_weekly_summary cw
    ON cw.wm_yr_wk = c.wm_yr_wk

INNER JOIN wbr_weekly_summary pw
    ON DATEDIFF(cw.week_start_date, pw.week_end_date) = 1
    AND cw.week_status = 'COMPLETE'
    AND pw.week_status = 'COMPLETE'

INNER JOIN wbr_category_summary p
    ON p.wm_yr_wk = pw.wm_yr_wk
    AND p.cat_id = c.cat_id

SET
    c.previous_wm_yr_wk = p.wm_yr_wk,

    c.wow_units_change =
        CAST(c.total_units_sold AS SIGNED)
        - CAST(p.total_units_sold AS SIGNED),

    c.wow_units_growth_pct =
        ROUND(
            (
                CAST(c.total_units_sold AS SIGNED)
                - CAST(p.total_units_sold AS SIGNED)
            ) * 100.0
            / NULLIF(p.total_units_sold, 0), 2
        ),

    c.wow_estimated_sales_value_change =
        ROUND(
            c.estimated_sales_value
            - p.estimated_sales_value, 2
        ),

    c.wow_estimated_sales_value_growth_pct =
        ROUND(
            (
                c.estimated_sales_value
                - p.estimated_sales_value
            ) * 100.0
            / NULLIF(p.estimated_sales_value, 0), 2
        );


-- COMMIT handled by Python orchestrator after validation.

/* =====================================================
   8. VALIDATION
   ===================================================== */


/* Product and category row counts */

SELECT
    'PRODUCT' AS summary_type,
    COUNT(*) AS total_rows,
    SUM(total_sales_records) AS sales_records,
    SUM(total_units_sold) AS units_sold
FROM wbr_product_summary;

SELECT
    'CATEGORY' AS summary_type,
    COUNT(*) AS total_rows,
    SUM(total_sales_records) AS sales_records,
    SUM(total_units_sold) AS units_sold
FROM wbr_category_summary;


/* Product reconciliation against weekly summary */

SELECT
    w.wm_yr_wk,
    w.total_sales_records,
    p.sales_records,
    w.total_units_sold,
    p.units_sold,
    w.estimated_sales_value,
    p.estimated_sales_value
FROM wbr_weekly_summary w

INNER JOIN (
    SELECT
        wm_yr_wk,
        SUM(total_sales_records) AS sales_records,
        SUM(total_units_sold) AS units_sold,
        SUM(estimated_sales_value) AS estimated_sales_value
    FROM wbr_product_summary
    GROUP BY wm_yr_wk
) p
ON p.wm_yr_wk = w.wm_yr_wk

WHERE
    w.total_sales_records <> p.sales_records
    OR w.total_units_sold <> p.units_sold
    OR w.estimated_sales_value <> p.estimated_sales_value;


/* Category reconciliation against weekly summary */

SELECT
    w.wm_yr_wk,
    w.total_sales_records,
    c.sales_records,
    w.total_units_sold,
    c.units_sold,
    w.estimated_sales_value,
    c.estimated_sales_value
FROM wbr_weekly_summary w

INNER JOIN (
    SELECT
        wm_yr_wk,
        SUM(total_sales_records) AS sales_records,
        SUM(total_units_sold) AS units_sold,
        SUM(estimated_sales_value) AS estimated_sales_value
    FROM wbr_category_summary
    GROUP BY wm_yr_wk
) c
ON c.wm_yr_wk = w.wm_yr_wk

WHERE
    w.total_sales_records <> c.sales_records
    OR w.total_units_sold <> c.units_sold
    OR w.estimated_sales_value <> c.estimated_sales_value;


/* Price accounting checks */

SELECT
    'PRODUCT' AS summary_type,
    SUM(
        priced_sales_records + unpriced_sales_records
        <> total_sales_records
    ) AS record_errors,
    SUM(
        priced_units_sold + unpriced_units_sold
        <> total_units_sold
    ) AS unit_errors
FROM wbr_product_summary;

SELECT
    'CATEGORY' AS summary_type,
    SUM(
        priced_sales_records + unpriced_sales_records
        <> total_sales_records
    ) AS record_errors,
    SUM(
        priced_units_sold + unpriced_units_sold
        <> total_units_sold
    ) AS unit_errors
FROM wbr_category_summary;


/* WoW comparison coverage */

SELECT
    'PRODUCT' AS summary_type,
    COUNT(*) AS total_rows,
    SUM(previous_wm_yr_wk IS NOT NULL) AS comparable_rows
FROM wbr_product_summary;

SELECT
    'CATEGORY' AS summary_type,
    COUNT(*) AS total_rows,
    SUM(previous_wm_yr_wk IS NOT NULL) AS comparable_rows
FROM wbr_category_summary;


/* Latest complete week: category performance */

SELECT
    c.cat_id,
    c.total_units_sold,
    c.wow_units_change,
    c.wow_units_growth_pct,
    c.estimated_sales_value,
    c.wow_estimated_sales_value_growth_pct,
    c.active_products,
    c.active_stores

FROM wbr_category_summary c

INNER JOIN wbr_weekly_summary w
    ON w.wm_yr_wk = c.wm_yr_wk

WHERE w.week_status = 'COMPLETE'

AND w.week_start_date = (
    SELECT MAX(week_start_date)
    FROM wbr_weekly_summary
    WHERE week_status = 'COMPLETE'
)

ORDER BY c.total_units_sold DESC;


/* Latest complete week: top 20 product declines */

SELECT
    p.item_id,
    p.dept_id,
    p.cat_id,
    ps.total_units_sold,
    ps.wow_units_change,
    ps.wow_units_growth_pct,
    ps.estimated_sales_value,
    ps.wow_estimated_sales_value_growth_pct,
    ps.active_stores

FROM wbr_product_summary ps

INNER JOIN dim_product p
    ON p.product_key = ps.product_key

INNER JOIN wbr_weekly_summary w
    ON w.wm_yr_wk = ps.wm_yr_wk

WHERE w.week_status = 'COMPLETE'

AND w.week_start_date = (
    SELECT MAX(week_start_date)
    FROM wbr_weekly_summary
    WHERE week_status = 'COMPLETE'
)

AND ps.wow_units_change < 0

ORDER BY ps.wow_units_change ASC

LIMIT 20;


/* END OF STAGE 7 */

