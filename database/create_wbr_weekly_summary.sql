CREATE TABLE IF NOT EXISTS wbr_weekly_summary (
    wm_yr_wk SMALLINT UNSIGNED NOT NULL,
    week_start_date DATE NOT NULL,
    week_end_date DATE NOT NULL,
    calendar_days TINYINT UNSIGNED NOT NULL,
    sales_days TINYINT UNSIGNED NOT NULL,
    week_status VARCHAR(15) NOT NULL,
    total_sales_records BIGINT UNSIGNED NOT NULL DEFAULT 0,
    total_units_sold BIGINT UNSIGNED NOT NULL DEFAULT 0,
    priced_sales_records BIGINT UNSIGNED NOT NULL DEFAULT 0,
    unpriced_sales_records BIGINT UNSIGNED NOT NULL DEFAULT 0,
    priced_units_sold BIGINT UNSIGNED NOT NULL DEFAULT 0,
    unpriced_units_sold BIGINT UNSIGNED NOT NULL DEFAULT 0,
    estimated_sales_value DECIMAL(18,2) NOT NULL DEFAULT 0.00,
    average_selling_price DECIMAL(12,4) DEFAULT NULL,
    price_record_coverage_pct DECIMAL(6,2) DEFAULT NULL,
    price_unit_coverage_pct DECIMAL(6,2) DEFAULT NULL,
    active_stores TINYINT UNSIGNED NOT NULL DEFAULT 0,
    active_products SMALLINT UNSIGNED NOT NULL DEFAULT 0,
    previous_wm_yr_wk SMALLINT UNSIGNED DEFAULT NULL,
    wow_units_change BIGINT DEFAULT NULL,
    wow_units_growth_pct DECIMAL(9,2) DEFAULT NULL,
    wow_estimated_sales_value_change DECIMAL(18,2) DEFAULT NULL,
    wow_estimated_sales_value_growth_pct DECIMAL(9,2) DEFAULT NULL,

    PRIMARY KEY (wm_yr_wk),
    KEY idx_wbr_week_dates (week_start_date, week_end_date),
    KEY idx_wbr_week_status (week_status),

    CONSTRAINT fk_wbr_weekly_summary_week
        FOREIGN KEY (wm_yr_wk) REFERENCES dim_week (wm_yr_wk),

    CONSTRAINT chk_wbr_week_status
        CHECK (week_status IN ('COMPLETE', 'INCOMPLETE'))
) ENGINE=InnoDB
  DEFAULT CHARSET=utf8mb4
  COLLATE=utf8mb4_0900_ai_ci;
