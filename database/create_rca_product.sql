CREATE TABLE IF NOT EXISTS rca_product_contribution (
    wm_yr_wk SMALLINT UNSIGNED NOT NULL,
    product_key SMALLINT UNSIGNED NOT NULL,
    units_change BIGINT NOT NULL,
    decline_units BIGINT NOT NULL,
    contribution_to_net_decline_pct DECIMAL(12,4),
    product_growth_pct DECIMAL(9,2),
    contribution_rank INT UNSIGNED,
    PRIMARY KEY (wm_yr_wk, product_key),
    INDEX idx_rca_product_rank (wm_yr_wk, contribution_rank)
);
