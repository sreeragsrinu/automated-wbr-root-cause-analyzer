USE cart_operations_analytics;

CREATE TABLE IF NOT EXISTS rca_config (
    config_key VARCHAR(50) NOT NULL,
    numeric_value DECIMAL(10,2) NOT NULL,
    description VARCHAR(255) NOT NULL,
    PRIMARY KEY (config_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS rca_weekly_analysis (
    wm_yr_wk SMALLINT UNSIGNED NOT NULL,
    previous_wm_yr_wk SMALLINT UNSIGNED NOT NULL,
    analysis_date DATE NOT NULL,
    current_units BIGINT UNSIGNED NOT NULL,
    previous_units BIGINT UNSIGNED NOT NULL,
    units_change BIGINT NOT NULL,
    units_growth_pct DECIMAL(9,2) DEFAULT NULL,
    current_estimated_value DECIMAL(18,2) NOT NULL,
    previous_estimated_value DECIMAL(18,2) NOT NULL,
    estimated_value_change DECIMAL(18,2) DEFAULT NULL,
    estimated_value_growth_pct DECIMAL(9,2) DEFAULT NULL,
    analysis_status VARCHAR(30) NOT NULL,
    PRIMARY KEY (wm_yr_wk)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
