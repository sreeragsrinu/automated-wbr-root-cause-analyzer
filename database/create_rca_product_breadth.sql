CREATE TABLE IF NOT EXISTS rca_product_breadth (
    wm_yr_wk SMALLINT UNSIGNED NOT NULL PRIMARY KEY,
    total_products INT NOT NULL,
    declining_products INT NOT NULL,
    growing_products INT NOT NULL,
    unchanged_products INT NOT NULL,
    gross_decline_units BIGINT NOT NULL,
    growth_offsets BIGINT NOT NULL,
    net_units_change BIGINT NOT NULL,
    declining_product_pct DECIMAL(6,2),
    FOREIGN KEY (wm_yr_wk) REFERENCES dim_week(wm_yr_wk)
);
