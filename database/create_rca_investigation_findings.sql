CREATE TABLE IF NOT EXISTS rca_investigation_findings (
    wm_yr_wk SMALLINT UNSIGNED NOT NULL,
    finding_type VARCHAR(20) NOT NULL,
    entity_key VARCHAR(50) NOT NULL,
    entity_name VARCHAR(100) NOT NULL,
    units_change BIGINT NOT NULL,
    decline_units BIGINT NOT NULL,
    contribution_pct DECIMAL(12,4),
    growth_pct DECIMAL(9,2),
    contribution_rank INT UNSIGNED NOT NULL,

    PRIMARY KEY (wm_yr_wk, finding_type, entity_key),
    KEY idx_rca_findings_rank (wm_yr_wk, finding_type, contribution_rank),
    CONSTRAINT fk_rca_findings_week
        FOREIGN KEY (wm_yr_wk) REFERENCES dim_week(wm_yr_wk)
);
