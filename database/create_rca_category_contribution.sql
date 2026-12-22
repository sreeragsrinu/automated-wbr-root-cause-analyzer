CREATE TABLE IF NOT EXISTS rca_category_contribution (
    wm_yr_wk SMALLINT UNSIGNED NOT NULL,
    cat_id VARCHAR(20) NOT NULL,
    units_change BIGINT NOT NULL,
    decline_units BIGINT NOT NULL,
    contribution_to_net_decline_pct DECIMAL(9,2) DEFAULT NULL,
    category_growth_pct DECIMAL(9,2) DEFAULT NULL,
    contribution_rank SMALLINT UNSIGNED DEFAULT NULL,

    PRIMARY KEY (wm_yr_wk, cat_id),
    KEY idx_rca_category_rank (wm_yr_wk, contribution_rank)
)
ENGINE=InnoDB
DEFAULT CHARSET=utf8mb4
COLLATE=utf8mb4_0900_ai_ci;
