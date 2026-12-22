CREATE TABLE IF NOT EXISTS rca_weekly_summary (
    wm_yr_wk SMALLINT UNSIGNED NOT NULL PRIMARY KEY,
    previous_wm_yr_wk SMALLINT UNSIGNED NOT NULL,
    current_units BIGINT UNSIGNED NOT NULL,
    previous_units BIGINT UNSIGNED NOT NULL,
    units_change BIGINT NOT NULL,
    units_growth_pct DECIMAL(9,2),
    current_estimated_value DECIMAL(18,2),
    estimated_value_change DECIMAL(18,2),
    estimated_value_growth_pct DECIMAL(9,2),
    analysis_status VARCHAR(30) NOT NULL,

    total_categories INT NOT NULL,
    declining_categories INT NOT NULL,
    declining_category_pct DECIMAL(6,2),

    total_stores INT NOT NULL,
    declining_stores INT NOT NULL,
    declining_store_pct DECIMAL(6,2),

    total_products INT NOT NULL,
    declining_products INT NOT NULL,
    declining_product_pct DECIMAL(6,2),

    FOREIGN KEY (wm_yr_wk) REFERENCES dim_week(wm_yr_wk)
);
