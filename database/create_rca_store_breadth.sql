CREATE TABLE IF NOT EXISTS rca_store_breadth (
    wm_yr_wk SMALLINT UNSIGNED NOT NULL PRIMARY KEY,
    total_stores INT NOT NULL,
    declining_stores INT NOT NULL,
    growing_stores INT NOT NULL,
    unchanged_stores INT NOT NULL,
    gross_decline_units BIGINT NOT NULL,
    growth_offsets BIGINT NOT NULL,
    net_units_change BIGINT NOT NULL,
    declining_store_pct DECIMAL(6,2),
    FOREIGN KEY (wm_yr_wk) REFERENCES dim_week(wm_yr_wk)
);
