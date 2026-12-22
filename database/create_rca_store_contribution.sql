CREATE TABLE IF NOT EXISTS rca_store_contribution (
    wm_yr_wk SMALLINT UNSIGNED NOT NULL,
    store_key TINYINT UNSIGNED NOT NULL,
    units_change BIGINT NOT NULL,
    decline_units BIGINT NOT NULL,
    contribution_to_net_decline_pct DECIMAL(9,2) DEFAULT NULL,
    store_growth_pct DECIMAL(9,2) DEFAULT NULL,
    contribution_rank SMALLINT UNSIGNED DEFAULT NULL,

    PRIMARY KEY (wm_yr_wk, store_key),
    KEY idx_rca_store_rank (wm_yr_wk, contribution_rank)
)
ENGINE=InnoDB
DEFAULT CHARSET=utf8mb4
COLLATE=utf8mb4_0900_ai_ci;
