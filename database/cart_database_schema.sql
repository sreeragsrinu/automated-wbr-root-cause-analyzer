-- =====================================================================
-- cart_database_schema.sql  (revision 2)
-- Project : Automated WBR Reporting + Operations Root Cause Analyzer
-- Business: Cart (fictional retail / e-commerce company)
-- Source  : Walmart M5 Forecasting dataset
-- Target  : MySQL 8.0.22+ recommended (CHECK constraints need 8.0.16+;
--           derived-condition pushdown for views needs 8.0.22+)
-- =====================================================================
--
-- HOW TO RUN THIS FILE
--   The executable part of this file is DDL only. It needs no data, no
--   external files and no other scripts, so it can be run on a brand-new
--   server before any data exists.
--
--   MODE 1 - SAFE (default, repeatable)
--     Run the whole file. It only uses CREATE ... IF NOT EXISTS and
--     CREATE OR REPLACE VIEW. It never drops or truncates anything, so
--     re-running it on a loaded database leaves all data untouched.
--     Limitation: IF NOT EXISTS does not alter an existing table whose
--     definition differs. Use the schema self-check in PART 6 to detect
--     drift.
--
--   MODE 2 - RESET (destructive, manual only)
--     Uncomment the reset block in PART 0 to drop everything and rebuild.
--     This deletes all loaded data.
--
--   Parts 7 to 9 (load templates, staging checks, post-load validation)
--   are inside block comments, so running this file never triggers a
--   long-running load or a 59-million-row scan. Copy a section into a
--   separate SQL tab and remove the comment delimiters to use it.
--
-- WHAT CHANGED IN REVISION 2
--   * Safe, repeatable initialization (modes above) and session settings
--   * Staging tables (stg_*) and a load audit table (etl_load_audit)
--   * Bulk-loading strategy and batch templates for the ~59.18M sales rows
--   * Full post-load validation suite (PK, FK, missing relationships,
--     row counts, data-type fit, control totals)
--   * Revenue renamed to estimated_sales_value in all views and clearly
--     documented as an estimate (see REVENUE DISCLAIMER)
--   * Foreign keys now use MySQL default referential actions (RESTRICT /
--     NO ACTION) instead of spelling them out
--   * Removed a misleading "stock-out" remark (M5 has no inventory data)
--   * View performance notes added (see PART 5)
--   * Star schema, table names, keys and relationships are unchanged
--
-- MODEL OVERVIEW (star schema)
--
--                    dim_week (wm_yr_wk)
--                      ^            ^
--                      |            |
--   dim_date <---- fact_sales    fact_prices
--                      |   \         |   \
--                      |    \        |    \
--                 dim_store  dim_product   (both facts reference
--                                           dim_store and dim_product)
--
-- SOURCE -> TARGET MAPPING
--   calendar.csv                  -> stg_calendar -> dim_week, dim_date
--   sales_train_evaluation.csv    -> stg_item_store -> dim_store, dim_product
--                                 -> stg_sales_long (melted) -> fact_sales
--   sell_prices.csv               -> stg_sell_prices -> fact_prices
--   sales_train_validation.csv    -> NOT LOADED (subset of evaluation;
--                                    used only for one-time reconciliation)
--
-- PRIMARY SOURCE DECISION
--   sales_train_evaluation.csv (d_1..d_1941) is a superset of
--   sales_train_validation.csv (d_1..d_1913). Loading both would count
--   d_1..d_1913 twice. Load evaluation only. The composite primary key on
--   fact_sales also makes an accidental duplicate load fail.
--
-- SCOPE: WHAT THIS DATABASE CAN AND CANNOT SUPPORT
--   Supported : units sold, shelf price, estimated sales value, calendar
--               and events, SNAP-day flags, store / state, item /
--               department / category.
--   NOT supported (no source data): inventory or stock levels, stock-outs,
--               delivery times, cancellations, orders, customers, cost,
--               margin, promotions or discounts. Root-cause analysis is
--               limited to the drivers above (price changes, events,
--               SNAP days, store, state, category, seasonality).
--   Note      : a zero in units_sold cannot tell "no demand" apart from
--               "not available". A missing price row means the item had
--               no price (was not listed) in that store that week.
--
-- REVENUE DISCLAIMER
--   M5 contains no revenue column. Everything named estimated_sales_value
--   is units_sold x the weekly sell_price. It is an ESTIMATED SALES VALUE,
--   NOT verified actual revenue: it ignores discounts, SNAP effects,
--   mid-week price changes, returns and taxes, none of which exist in M5.
--   Where a price row is missing, the value is NULL and is excluded from
--   SUMs; the weekly views expose units_without_price so that gap stays
--   visible. Label this metric "Estimated Sales Value" in Power BI.
--
-- TECHNICAL (non-business) COLUMNS
--   date_key, store_key, product_key are surrogate integer keys. date_key
--   is the numeric part of the source d value (d_17 -> 17). store_key and
--   product_key are assigned by the loader. Every other column in the star
--   schema exists in the source files (calendar_date is the source column
--   date, renamed to avoid the SQL keyword). stg_* and etl_load_audit are
--   operational tables, not business data.
--
-- DATA TYPE FIT (checked against the known M5 value ranges)
--   Column                 Type                 M5 values                    Fits
--   units_sold             SMALLINT UNSIGNED    0 .. high hundreds (limit    yes
--                          (0..65,535)          65,535); no negatives
--   sell_price             DECIMAL(6,2)         about 0.01 .. 107.32, two    yes
--                          (up to 9,999.99)     decimals (limit 9,999.99)
--   wm_yr_wk               SMALLINT UNSIGNED    11101 .. 11621               yes
--   date_key               SMALLINT UNSIGNED    1 .. 1,969                   yes
--   store_key              TINYINT UNSIGNED     1 .. 10 (limit 255)          yes
--   product_key            SMALLINT UNSIGNED    1 .. 3,049 (limit 65,535)    yes
--   store_id               VARCHAR(10)          max 4 chars (e.g. CA_1)      yes
--   item_id                VARCHAR(20)          max 15 chars (HOUSEHOLD_1_001) yes
--   dept_id / cat_id       VARCHAR(20)          max 11 / 9 chars             yes
--   d                      VARCHAR(8)           max 6 chars (d_1969)         yes
--   weekday                VARCHAR(9)           longest is Wednesday (9)     yes
--   event_name_1/2         VARCHAR(50)          longest about 20 chars       yes
--   event_type_1/2         VARCHAR(20)          longest 9 chars (Religious)  yes
--   These ranges come from the published M5 structure and your profiling
--   results. They are confirmed against the real files by the staging
--   checks in PART 8 BEFORE data is published, because values that do not
--   fit would otherwise be rejected or rounded during the load.
--
-- ROW COUNT EXPECTATIONS
--   dim_week 282 (1,969 days / 7, rounded up) | dim_date 1,969
--   dim_store 10 | dim_product 3,049
--   fact_sales 59,181,090 (30,490 series x 1,941 days)
--   fact_prices 6,841,121
-- =====================================================================


-- =====================================================================
-- PART 0: SESSION SETTINGS AND OPTIONAL RESET
-- =====================================================================

-- Strict mode makes out-of-range or truncated values fail loudly instead
-- of being silently altered. ONLY_FULL_GROUP_BY keeps the views valid
-- under MySQL defaults. Session scope only.
SET SESSION sql_mode = 'ONLY_FULL_GROUP_BY,STRICT_ALL_TABLES,NO_ZERO_IN_DATE,NO_ZERO_DATE,ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION';
SET NAMES utf8mb4;

-- ---------------------------------------------------------------------
-- RESET BLOCK (MODE 2). DESTRUCTIVE. Uncomment only to rebuild from zero.
-- ---------------------------------------------------------------------
-- DROP DATABASE IF EXISTS cart_operations_analytics;
-- (Dropping the database removes every table, view and row. After this,
--  the statements below recreate an empty schema.)

CREATE DATABASE IF NOT EXISTS cart_operations_analytics
    DEFAULT CHARACTER SET utf8mb4
    DEFAULT COLLATE utf8mb4_0900_ai_ci;

USE cart_operations_analytics;


-- =====================================================================
-- PART 1: DIMENSION TABLES
-- =====================================================================

-- ---------------------------------------------------------------------
-- dim_week
-- Purpose : Referential anchor for Walmart weeks (wm_yr_wk). wm_yr_wk
--           repeats 7 times in dim_date, so it cannot be the target of a
--           clean foreign key there. Used by dim_date.wm_yr_wk and
--           fact_prices.wm_yr_wk.
-- Grain   : one row per distinct wm_yr_wk (expected 282 rows)
-- Note    : Deliberately has no other columns. Week start/end dates are
--           derived from dim_date in the view vw_week_calendar.
-- Load    : before dim_date.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS dim_week (
    wm_yr_wk SMALLINT UNSIGNED NOT NULL COMMENT 'Walmart week id, e.g. 11101 (source: calendar.wm_yr_wk)',
    PRIMARY KEY (wm_yr_wk)
) ENGINE = InnoDB
  COMMENT = 'One row per Walmart week (Saturday-Friday). Anchor for week-level foreign keys.';

-- ---------------------------------------------------------------------
-- dim_date
-- Purpose : Calendar attributes and events. Connects to sales through the
--           M5 day identifier d (d_1 .. d_1969).
-- Grain   : one row per day (expected 1,969 rows)
-- Note    : d_1942..d_1969 exist in the calendar but have no loaded sales
--           (evaluation data ends at d_1941 = 2016-05-22).
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS dim_date (
    date_key      SMALLINT UNSIGNED NOT NULL COMMENT 'Numeric part of d (d_17 -> 17). Technical surrogate key',
    d             VARCHAR(8)        NOT NULL COMMENT 'Source day identifier, e.g. d_1 (source: calendar.d)',
    calendar_date DATE              NOT NULL COMMENT 'Calendar date (source: calendar.date)',
    wm_yr_wk      SMALLINT UNSIGNED NOT NULL COMMENT 'Walmart week id; join key to prices (source: calendar.wm_yr_wk)',
    weekday       VARCHAR(9)        NOT NULL COMMENT 'Day name, e.g. Saturday (source: calendar.weekday)',
    wday          TINYINT UNSIGNED  NOT NULL COMMENT 'Day of week, 1=Saturday .. 7=Friday (source: calendar.wday)',
    `month`       TINYINT UNSIGNED  NOT NULL COMMENT 'Calendar month 1-12 (source: calendar.month)',
    `year`        SMALLINT UNSIGNED NOT NULL COMMENT 'Calendar year (source: calendar.year)',
    event_name_1  VARCHAR(50) NULL COMMENT 'First event on this day; NULL = no event (source: calendar.event_name_1)',
    event_type_1  VARCHAR(20) NULL COMMENT 'Type of first event (source: calendar.event_type_1)',
    event_name_2  VARCHAR(50) NULL COMMENT 'Second event on this day, rare (source: calendar.event_name_2)',
    event_type_2  VARCHAR(20) NULL COMMENT 'Type of second event (source: calendar.event_type_2)',
    snap_CA       TINYINT UNSIGNED  NOT NULL COMMENT 'SNAP benefits day flag for California stores (source: calendar.snap_CA)',
    snap_TX       TINYINT UNSIGNED  NOT NULL COMMENT 'SNAP benefits day flag for Texas stores (source: calendar.snap_TX)',
    snap_WI       TINYINT UNSIGNED  NOT NULL COMMENT 'SNAP benefits day flag for Wisconsin stores (source: calendar.snap_WI)',

    PRIMARY KEY (date_key),

    -- Natural key from the source; guarantees one row per day identifier.
    UNIQUE KEY uq_dim_date_d (d),
    -- One row per calendar date; also serves date-range filters.
    UNIQUE KEY uq_dim_date_calendar_date (calendar_date),
    -- Weekly rollups and the fact_sales -> fact_prices week lookup; also
    -- supports the foreign key to dim_week.
    KEY idx_dim_date_wm_yr_wk (wm_yr_wk, date_key),
    -- Monthly and yearly rollups.
    KEY idx_dim_date_year_month (`year`, `month`),

    CONSTRAINT fk_dim_date_week
        FOREIGN KEY (wm_yr_wk) REFERENCES dim_week (wm_yr_wk),

    -- d must match the surrogate key (d_17 <-> 17).
    CONSTRAINT ck_dim_date_d_matches_key CHECK (d = CONCAT('d_', date_key)),
    CONSTRAINT ck_dim_date_wday  CHECK (wday  BETWEEN 1 AND 7),
    CONSTRAINT ck_dim_date_month CHECK (`month` BETWEEN 1 AND 12),
    CONSTRAINT ck_dim_date_snap  CHECK (snap_CA IN (0,1) AND snap_TX IN (0,1) AND snap_WI IN (0,1)),
    -- Event names and types are expected to be populated together.
    CONSTRAINT ck_dim_date_event1_pair
        CHECK ((event_name_1 IS NULL AND event_type_1 IS NULL)
            OR (event_name_1 IS NOT NULL AND event_type_1 IS NOT NULL)),
    CONSTRAINT ck_dim_date_event2_pair
        CHECK ((event_name_2 IS NULL AND event_type_2 IS NULL)
            OR (event_name_2 IS NOT NULL AND event_type_2 IS NOT NULL)),
    -- A second event only occurs alongside a first event.
    CONSTRAINT ck_dim_date_event2_needs_event1
        CHECK (event_name_2 IS NULL OR event_name_1 IS NOT NULL)
) ENGINE = InnoDB
  COMMENT = 'Calendar dimension (from calendar.csv). One row per day; joins to fact_sales via date_key (d).';

-- ---------------------------------------------------------------------
-- dim_store
-- Purpose : Store and state attributes for store performance comparison.
-- Grain   : one row per store (expected 10 rows)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS dim_store (
    store_key TINYINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT 'Technical surrogate key',
    store_id  VARCHAR(10)      NOT NULL COMMENT 'Source store id, e.g. CA_1 (source: store_id)',
    state_id  CHAR(2)          NOT NULL COMMENT 'State code, e.g. CA, TX, WI (source: state_id)',

    PRIMARY KEY (store_key),
    -- Natural key; the loader maps store_id -> store_key.
    UNIQUE KEY uq_dim_store_store_id (store_id),
    -- State-level rollups and state-to-SNAP mapping.
    KEY idx_dim_store_state (state_id),

    -- M5 naming convention: store_id starts with its state code.
    CONSTRAINT ck_dim_store_state_prefix CHECK (LEFT(store_id, 2) = state_id)
) ENGINE = InnoDB
  COMMENT = 'Store dimension derived from sales_train_evaluation.csv (store_id, state_id).';

-- ---------------------------------------------------------------------
-- dim_product
-- Purpose : Item, department and category hierarchy for product and
--           category performance analysis.
-- Grain   : one row per item (expected 3,049 rows), NOT per item-store.
--           The M5 id column (item_store_validation/evaluation) is not
--           stored; it is fully determined by item_id + store_id.
-- Hierarchy: cat_id -> dept_id -> item_id (denormalized, star-schema style)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS dim_product (
    product_key SMALLINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT 'Technical surrogate key',
    item_id     VARCHAR(20)       NOT NULL COMMENT 'Source item id, e.g. FOODS_3_090 (source: item_id)',
    dept_id     VARCHAR(20)       NOT NULL COMMENT 'Department id, e.g. FOODS_3 (source: dept_id)',
    cat_id      VARCHAR(20)       NOT NULL COMMENT 'Category id: FOODS, HOBBIES or HOUSEHOLD (source: cat_id)',

    PRIMARY KEY (product_key),
    -- Natural key; the loader maps item_id -> product_key.
    UNIQUE KEY uq_dim_product_item_id (item_id),
    -- Category / department rollups (category -> department drill-down).
    KEY idx_dim_product_cat_dept (cat_id, dept_id),

    -- M5 naming conventions: item_id starts with dept_id, dept_id starts with cat_id.
    CONSTRAINT ck_dim_product_item_dept CHECK (LEFT(item_id, CHAR_LENGTH(dept_id)) = dept_id),
    CONSTRAINT ck_dim_product_dept_cat  CHECK (LEFT(dept_id, CHAR_LENGTH(cat_id)) = cat_id)
) ENGINE = InnoDB
  COMMENT = 'Product dimension derived from sales_train_evaluation.csv (item_id, dept_id, cat_id).';


-- =====================================================================
-- PART 2: FACT TABLES
-- =====================================================================

-- ---------------------------------------------------------------------
-- fact_sales
-- Purpose : Daily units sold per item per store (long format).
-- Grain   : date x store x product (expected 59,181,090 rows =
--           30,490 item-store series x 1,941 days)
-- Source  : sales_train_evaluation.csv ONLY. Each d_N column becomes a
--           row with date_key = N. Zero-sales days are kept (dense table).
-- Design  : * Clustered PK (date_key, store_key, product_key) makes
--             date-range scans (WBR weeks, months) contiguous on disk and
--             makes in-order bulk inserts append-friendly.
--           * No partitioning, because InnoDB does not support foreign
--             keys on partitioned tables.
--           * No revenue column: M5 has none. Estimated sales value is
--             derived in the views (see REVENUE DISCLAIMER).
--           * units_sold UNSIGNED already rejects negative values.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS fact_sales (
    date_key    SMALLINT UNSIGNED NOT NULL COMMENT 'FK to dim_date (numeric part of d_N)',
    store_key   TINYINT UNSIGNED  NOT NULL COMMENT 'FK to dim_store',
    product_key SMALLINT UNSIGNED NOT NULL COMMENT 'FK to dim_product',
    units_sold  SMALLINT UNSIGNED NOT NULL COMMENT 'Units sold that day (value of the d_N cell)',

    -- Primary key doubles as the guard against duplicate loads
    -- (e.g. loading validation and evaluation both).
    PRIMARY KEY (date_key, store_key, product_key),

    -- Per-series access (one item in one store across time): trend and
    -- time-series review. Also supports the store foreign key.
    KEY idx_fact_sales_store_product_date (store_key, product_key, date_key),
    -- Per-product access across stores and time. Also supports the
    -- product foreign key.
    KEY idx_fact_sales_product_date (product_key, date_key),

    CONSTRAINT fk_fact_sales_date
        FOREIGN KEY (date_key)    REFERENCES dim_date (date_key),
    CONSTRAINT fk_fact_sales_store
        FOREIGN KEY (store_key)   REFERENCES dim_store (store_key),
    CONSTRAINT fk_fact_sales_product
        FOREIGN KEY (product_key) REFERENCES dim_product (product_key)
) ENGINE = InnoDB
  COMMENT = 'Daily units sold per store per item (long format of sales_train_evaluation.csv).';

-- ---------------------------------------------------------------------
-- fact_prices
-- Purpose : Weekly shelf price per item per store. Enables price-versus-
--           sales analysis and estimated sales value.
-- Grain   : store x product x Walmart week (expected 6,841,121 rows)
-- Source  : sell_prices.csv (store_id, item_id, wm_yr_wk, sell_price).
-- Join    : fact_sales -> dim_date (wm_yr_wk) -> fact_prices on
--           (store_key, product_key, wm_yr_wk). The clustered PK matches
--           this join exactly: one primary-key lookup per sales row, and
--           no row fan-out because the key is unique.
-- Note    : A missing price row means the item had no price in that store
--           that week. Missing rows are expected.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS fact_prices (
    store_key   TINYINT UNSIGNED  NOT NULL COMMENT 'FK to dim_store (from source store_id)',
    product_key SMALLINT UNSIGNED NOT NULL COMMENT 'FK to dim_product (from source item_id)',
    wm_yr_wk    SMALLINT UNSIGNED NOT NULL COMMENT 'FK to dim_week (source: wm_yr_wk)',
    sell_price  DECIMAL(6,2)      NOT NULL COMMENT 'Shelf price for that week (source: sell_price)',

    PRIMARY KEY (store_key, product_key, wm_yr_wk),

    -- Week-level scans (price changes across the chain in a week). Also
    -- supports the week foreign key.
    KEY idx_fact_prices_week_store (wm_yr_wk, store_key),
    -- Price history of one product across stores and weeks. Also supports
    -- the product foreign key.
    KEY idx_fact_prices_product_week (product_key, wm_yr_wk),

    CONSTRAINT fk_fact_prices_store
        FOREIGN KEY (store_key)   REFERENCES dim_store (store_key),
    CONSTRAINT fk_fact_prices_product
        FOREIGN KEY (product_key) REFERENCES dim_product (product_key),
    CONSTRAINT fk_fact_prices_week
        FOREIGN KEY (wm_yr_wk)    REFERENCES dim_week (wm_yr_wk),

    -- Profiling found no missing or non-positive prices.
    CONSTRAINT ck_fact_prices_positive CHECK (sell_price > 0)
) ENGINE = InnoDB
  COMMENT = 'Weekly sell price per store per item (sell_prices.csv).';


-- =====================================================================
-- PART 3: STAGING TABLES AND LOAD AUDIT (operational, not business data)
-- =====================================================================
-- Staging tables have NO foreign keys and NO secondary indexes so raw
-- loads are as fast as possible. Types are deliberately WIDER than the
-- target columns, so out-of-range values are caught by the staging checks
-- in PART 8 instead of failing mid-load. Contents are temporary: truncate
-- each staging table after its data is published and validated.
-- If your server sets sql_require_primary_key=ON (common on managed
-- services), add a surrogate AUTO_INCREMENT primary key to each stg_ table.
--
-- IMPORTANT: the wide sales CSV (1,947 columns) can never be loaded into
-- MySQL directly. InnoDB allows at most 1,017 columns per table. The
-- wide-to-long conversion therefore happens in the Python ETL, which
-- writes the long-format CSV chunks that stg_sales_long receives.
-- ---------------------------------------------------------------------

-- Raw copy of calendar.csv (same 14 columns, same order).
CREATE TABLE IF NOT EXISTS stg_calendar (
    calendar_date DATE         NULL COMMENT 'source: date',
    wm_yr_wk      INT          NULL COMMENT 'source: wm_yr_wk',
    weekday       VARCHAR(20)  NULL COMMENT 'source: weekday',
    wday          INT          NULL COMMENT 'source: wday',
    `month`       INT          NULL COMMENT 'source: month',
    `year`        INT          NULL COMMENT 'source: year',
    d             VARCHAR(20)  NULL COMMENT 'source: d',
    event_name_1  VARCHAR(100) NULL COMMENT 'source: event_name_1 (empty text converted to NULL on load)',
    event_type_1  VARCHAR(50)  NULL COMMENT 'source: event_type_1',
    event_name_2  VARCHAR(100) NULL COMMENT 'source: event_name_2',
    event_type_2  VARCHAR(50)  NULL COMMENT 'source: event_type_2',
    snap_CA       INT          NULL COMMENT 'source: snap_CA',
    snap_TX       INT          NULL COMMENT 'source: snap_TX',
    snap_WI       INT          NULL COMMENT 'source: snap_WI'
) ENGINE = InnoDB
  COMMENT = 'Staging copy of calendar.csv (1,969 rows). Truncate after dim_week / dim_date are published.';

-- The 30,490 item-store attribute rows taken from the first six columns of
-- sales_train_evaluation.csv (the id column is not needed).
CREATE TABLE IF NOT EXISTS stg_item_store (
    item_id  VARCHAR(30) NULL COMMENT 'source: item_id',
    dept_id  VARCHAR(30) NULL COMMENT 'source: dept_id',
    cat_id   VARCHAR(30) NULL COMMENT 'source: cat_id',
    store_id VARCHAR(30) NULL COMMENT 'source: store_id',
    state_id VARCHAR(30) NULL COMMENT 'source: state_id'
) ENGINE = InnoDB
  COMMENT = 'Staging for dim_store / dim_product (30,490 rows = 3,049 items x 10 stores).';

-- Long-format sales for ONE batch of day columns at a time (about 1.5M to
-- 3M rows). Natural keys are used here; surrogate keys are mapped in SQL
-- when the batch is published, so unmapped keys can be detected.
CREATE TABLE IF NOT EXISTS stg_sales_long (
    d_num      INT         NOT NULL COMMENT 'numeric part of the d_N column name (equals date_key)',
    store_id   VARCHAR(30) NOT NULL COMMENT 'source: store_id',
    item_id    VARCHAR(30) NOT NULL COMMENT 'source: item_id',
    units_sold INT         NOT NULL COMMENT 'value of the d_N cell'
) ENGINE = InnoDB
  COMMENT = 'Staging for one batch of melted sales rows. Truncate after each batch is published.';

-- Raw copy of sell_prices.csv (6,841,121 rows).
CREATE TABLE IF NOT EXISTS stg_sell_prices (
    store_id   VARCHAR(30)   NOT NULL COMMENT 'source: store_id',
    item_id    VARCHAR(30)   NOT NULL COMMENT 'source: item_id',
    wm_yr_wk   INT           NOT NULL COMMENT 'source: wm_yr_wk',
    sell_price DECIMAL(10,4) NOT NULL COMMENT 'source: sell_price (wider than the target so extra decimals are detectable)'
) ENGINE = InnoDB
  COMMENT = 'Staging copy of sell_prices.csv. Truncate after fact_prices is published and validated.';

-- Batch log used by the ETL to make loads restartable and auditable.
CREATE TABLE IF NOT EXISTS etl_load_audit (
    load_id        BIGINT UNSIGNED   NOT NULL AUTO_INCREMENT COMMENT 'Batch run id',
    target_table   VARCHAR(30)       NOT NULL COMMENT 'Table being loaded, e.g. fact_sales',
    batch_label    VARCHAR(60)       NOT NULL COMMENT 'Batch name, e.g. d_1-d_100 or a store_id',
    first_date_key SMALLINT UNSIGNED NULL COMMENT 'First day in the batch (sales batches)',
    last_date_key  SMALLINT UNSIGNED NULL COMMENT 'Last day in the batch (sales batches)',
    rows_staged    BIGINT UNSIGNED   NULL COMMENT 'Rows found in the staging table before publishing',
    rows_published BIGINT UNSIGNED   NULL COMMENT 'Rows inserted into the target table',
    status         ENUM('STARTED','COMPLETED','FAILED') NOT NULL DEFAULT 'STARTED' COMMENT 'Batch state',
    started_at     DATETIME          NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT 'Batch start time',
    finished_at    DATETIME          NULL COMMENT 'Batch end time',
    message        VARCHAR(500)      NULL COMMENT 'Error text or note',

    PRIMARY KEY (load_id),
    -- Lets the ETL ask: is this batch already COMPLETED? (restart / skip logic)
    KEY idx_etl_load_audit_batch (target_table, batch_label, status)
) ENGINE = InnoDB
  COMMENT = 'Operational load log. Not business data.';


-- =====================================================================
-- PART 4: ANALYTICAL VIEWS (no new stored data)
-- =====================================================================

-- ---------------------------------------------------------------------
-- vw_week_calendar
-- Derives week start/end from dim_date. M5 weeks run Saturday-Friday.
-- is_complete_week reflects the CALENDAR only; for sales completeness use
-- days_of_data in the weekly views below.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW vw_week_calendar AS
SELECT
    wm_yr_wk,
    MIN(calendar_date)  AS week_start_date,
    MAX(calendar_date)  AS week_end_date,
    MIN(date_key)       AS first_date_key,
    MAX(date_key)       AS last_date_key,
    COUNT(*)            AS days_in_week,
    (COUNT(*) = 7)      AS is_complete_week
FROM dim_date
GROUP BY wm_yr_wk;

-- ---------------------------------------------------------------------
-- vw_sales_enriched
-- Daily item-store grain with all dimensions, price, estimated sales
-- value, events and the SNAP flag that applies to the store's own state.
-- estimated_sales_value = units_sold x weekly sell_price. It is an
-- ESTIMATE, not verified revenue (see REVENUE DISCLAIMER); NULL when no
-- price row exists for that store, item and week.
-- Performance: ALGORITHM = MERGE lets MySQL push your WHERE clause into
-- the fact_sales scan. ALWAYS filter on date_key (or calendar_date). An
-- unfiltered SELECT from this view joins about 59M rows.
-- ---------------------------------------------------------------------
CREATE OR REPLACE ALGORITHM = MERGE VIEW vw_sales_enriched AS
SELECT
    f.date_key,
    d.calendar_date,
    d.wm_yr_wk,
    d.weekday,
    d.`month`,
    d.`year`,
    d.event_name_1,
    d.event_type_1,
    d.event_name_2,
    d.event_type_2,
    s.store_key,
    s.store_id,
    s.state_id,
    CASE s.state_id
        WHEN 'CA' THEN d.snap_CA
        WHEN 'TX' THEN d.snap_TX
        WHEN 'WI' THEN d.snap_WI
    END                              AS snap_active,
    p.product_key,
    p.item_id,
    p.dept_id,
    p.cat_id,
    f.units_sold,
    pr.sell_price,
    f.units_sold * pr.sell_price     AS estimated_sales_value
FROM fact_sales f
JOIN dim_date    d  ON d.date_key    = f.date_key
JOIN dim_store   s  ON s.store_key   = f.store_key
JOIN dim_product p  ON p.product_key = f.product_key
LEFT JOIN fact_prices pr
       ON pr.store_key   = f.store_key
      AND pr.product_key = f.product_key
      AND pr.wm_yr_wk    = d.wm_yr_wk;

-- ---------------------------------------------------------------------
-- vw_weekly_store_category
-- Weekly rollup by store and category: the core WBR dataset.
-- days_of_data = distinct sales days loaded for that week; use only weeks
-- with is_complete_week = 1 in WBR comparisons (the final loaded week has
-- only 2 days).
-- estimated_sales_value is an ESTIMATE (units x weekly price). It excludes
-- rows without a price; units_without_price shows how many units those
-- were, so the gap is visible.
-- Performance: this view has GROUP BY, so MySQL materializes it. Filter on
-- wm_yr_wk in the outer query (MySQL 8.0.22+ pushes that filter into the
-- aggregation). Without a filter it scans the whole fact table, and
-- COUNT(DISTINCT) adds temporary-table cost. For Power BI, copy the result
-- into a summary table instead of querying this view live.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW vw_weekly_store_category AS
SELECT
    d.wm_yr_wk,
    MIN(d.calendar_date)                  AS first_sales_date,
    MAX(d.calendar_date)                  AS last_sales_date,
    COUNT(DISTINCT f.date_key)            AS days_of_data,
    (COUNT(DISTINCT f.date_key) = 7)      AS is_complete_week,
    s.store_id,
    s.state_id,
    p.cat_id,
    SUM(f.units_sold)                     AS units_sold,
    SUM(f.units_sold * pr.sell_price)     AS estimated_sales_value,
    SUM(CASE WHEN pr.sell_price IS NULL THEN f.units_sold ELSE 0 END) AS units_without_price
FROM fact_sales f
JOIN dim_date    d  ON d.date_key    = f.date_key
JOIN dim_store   s  ON s.store_key   = f.store_key
JOIN dim_product p  ON p.product_key = f.product_key
LEFT JOIN fact_prices pr
       ON pr.store_key   = f.store_key
      AND pr.product_key = f.product_key
      AND pr.wm_yr_wk    = d.wm_yr_wk
GROUP BY d.wm_yr_wk, s.store_id, s.state_id, p.cat_id;

-- ---------------------------------------------------------------------
-- vw_weekly_item_store_price_sales
-- Weekly item-store grain for price-versus-sales analysis (price change
-- versus units sold). estimated_sales_value is an ESTIMATE.
-- Performance: HEAVY. It produces up to about 8.4M groups from 59M rows
-- and needs a large temporary table. Always filter on wm_yr_wk (and ideally
-- store_key or product_key), or materialize it into a summary table.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW vw_weekly_item_store_price_sales AS
SELECT
    d.wm_yr_wk,
    f.store_key,
    f.product_key,
    COUNT(DISTINCT f.date_key)            AS days_of_data,
    SUM(f.units_sold)                     AS units_sold,
    pr.sell_price,
    SUM(f.units_sold) * pr.sell_price     AS estimated_sales_value
FROM fact_sales f
JOIN dim_date d ON d.date_key = f.date_key
LEFT JOIN fact_prices pr
       ON pr.store_key   = f.store_key
      AND pr.product_key = f.product_key
      AND pr.wm_yr_wk    = d.wm_yr_wk
GROUP BY d.wm_yr_wk, f.store_key, f.product_key, pr.sell_price;


-- =====================================================================
-- PART 5: VIEW PERFORMANCE NOTES
-- =====================================================================
--  1. No view is cheap when unfiltered. fact_sales holds about 59M rows,
--     and every view joins it to dim_date (one primary-key lookup per row).
--  2. vw_sales_enriched is mergeable, so filters on date_key / store /
--     product reach fact_sales. Use a date_key range or a single week.
--  3. The two weekly views contain GROUP BY, so MySQL materializes them.
--     MySQL 8.0.22+ pushes outer conditions on grouping columns (such as
--     wm_yr_wk) into the materialization; older versions do not.
--  4. COUNT(DISTINCT date_key) is the most expensive expression. Drop it
--     if you only need totals, and rely on dim_date to know which weeks
--     are complete.
--  5. vw_weekly_item_store_price_sales has the largest result set; the
--     temporary table can spill to disk (see tmp_table_size and
--     max_heap_table_size).
--  6. LEFT JOIN fact_prices cannot duplicate sales rows (its primary key
--     is unique), so totals are not inflated by the join.
--  7. Run ANALYZE TABLE on all tables after loading so the optimizer has
--     accurate statistics.
--  8. MySQL has no materialized views. For Power BI, publish weekly
--     summary tables (Phase 2) and import them. Do not use DirectQuery
--     against these views.


-- =====================================================================
-- PART 6: SCHEMA SELF-CHECK (cheap, safe to run at any time)
-- =====================================================================
-- Confirms the server version and lists tables and views with their
-- engines. Compare against the model overview to detect drift, since
-- CREATE TABLE IF NOT EXISTS will not alter an existing table.
-- Expected: 6 star-schema tables, 5 stg/audit tables, 4 views.
SELECT VERSION() AS mysql_version;

SELECT TABLE_NAME, TABLE_TYPE, ENGINE, TABLE_ROWS AS approx_rows
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = DATABASE()
ORDER BY TABLE_TYPE, TABLE_NAME;


-- =====================================================================
-- PART 7: BULK-LOADING STRATEGY AND LOAD TEMPLATES
-- (commented out: remove the comment delimiters of one block at a time)
-- =====================================================================
-- RECOMMENDED METHODS, in order of preference
--   1. Python writes long-format CSV chunks (50 to 100 day columns each,
--      about 1.5M to 3M rows) -> LOAD DATA LOCAL INFILE into stg_sales_long
--      -> validate -> INSERT ... SELECT into fact_sales in primary-key
--      order -> TRUNCATE staging. Default method; restartable per batch.
--   2. Same flow, but load the staging CSV with MySQL Shell
--      util.importTable (parallel, MySQL 8.0.17+). Faster when the CSV
--      is on the same host as the server.
--   3. Fallback only: Python multi-row INSERT with executemany in large
--      batches. Several times slower than LOAD DATA. Avoid pandas
--      to_sql for the fact tables.
--   NOT possible: loading the wide CSV into MySQL (1,017 column limit).
--
-- PREREQUISITES FOR LOAD DATA LOCAL INFILE
--   Server: local_infile = ON. Client: local_infile enabled (mysql
--   --local-infile=1, or the connector option). The server-side form
--   without LOCAL is restricted by secure_file_priv.
--
-- SESSION / SERVER SETTINGS THAT SPEED UP THE LOAD (restore afterwards)
--   * innodb_buffer_pool_size: 50 to 70 percent of RAM on a dedicated host.
--   * Redo log size: innodb_redo_log_capacity (8.0.30+) or
--     innodb_log_file_size (older) large enough to avoid constant flushing.
--   * innodb_flush_log_at_trx_commit = 2 during the load (risk: up to one
--     second of commits lost on a crash). Set it back to 1 afterwards.
--   * sql_log_bin = 0 for this session, only on a server without
--     replication and with the required privilege.
--   * foreign_key_checks = 0 ONLY while publishing fact tables, then run
--     the orphan checks in PART 9 (they replace the skipped checks).
--   * Keep unique_checks = 1. Primary-key duplicate detection must stay on.
--   * Do not leave any of these changed after the load.
--
-- BATCHING RULES
--   * Publish sales in date ranges (50 to 100 days per batch: 20 to 39
--     batches in total). Each batch is one transaction, so a failure rolls
--     back only that batch.
--   * Always INSERT ... SELECT ... ORDER BY the primary key. Inserts then
--     append to the end of the clustered index instead of splitting pages.
--   * Publish prices one store at a time (about 684K rows per store).
--
-- OPTIONAL (ADVANCED): faster first load of fact_sales
--   Dropping secondary indexes before the load and rebuilding them after
--   is faster than maintaining them row by row. The foreign keys that
--   depend on those indexes must be dropped first and re-added after, and
--   re-adding them with foreign_key_checks = 0 does NOT validate existing
--   rows, so the PART 9 orphan checks become mandatory. Use only for the
--   initial full load.
-- ---------------------------------------------------------------------

/*
-- ---- 7.0 Session settings for the load -------------------------------
SET SESSION foreign_key_checks = 0;
SET GLOBAL  innodb_flush_log_at_trx_commit = 2;
-- SET SESSION sql_log_bin = 0;

-- ---- 7.1 Calendar: load CSV into staging ----------------------------
-- Empty event cells become NULL through NULLIF.
LOAD DATA LOCAL INFILE 'calendar.csv'
INTO TABLE stg_calendar
CHARACTER SET utf8mb4
FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"'
LINES TERMINATED BY '\n'
IGNORE 1 LINES
(@date, @wm_yr_wk, @weekday, @wday, @month, @year, @d,
 @event_name_1, @event_type_1, @event_name_2, @event_type_2,
 @snap_CA, @snap_TX, @snap_WI)
SET calendar_date = @date, wm_yr_wk = @wm_yr_wk, weekday = @weekday,
    wday = @wday, `month` = @month, `year` = @year, d = @d,
    event_name_1 = NULLIF(@event_name_1, ''),
    event_type_1 = NULLIF(@event_type_1, ''),
    event_name_2 = NULLIF(@event_name_2, ''),
    event_type_2 = NULLIF(@event_type_2, ''),
    snap_CA = @snap_CA, snap_TX = @snap_TX, snap_WI = @snap_WI;

-- ---- 7.2 Run the PART 8 staging checks for stg_calendar, then publish -
INSERT INTO dim_week (wm_yr_wk)
SELECT DISTINCT c.wm_yr_wk
FROM stg_calendar c
WHERE NOT EXISTS (SELECT 1 FROM dim_week w WHERE w.wm_yr_wk = c.wm_yr_wk)
ORDER BY c.wm_yr_wk;

INSERT INTO dim_date
    (date_key, d, calendar_date, wm_yr_wk, weekday, wday, `month`, `year`,
     event_name_1, event_type_1, event_name_2, event_type_2,
     snap_CA, snap_TX, snap_WI)
SELECT CAST(SUBSTRING(c.d, 3) AS UNSIGNED), c.d, c.calendar_date, c.wm_yr_wk,
       c.weekday, c.wday, c.`month`, c.`year`,
       c.event_name_1, c.event_type_1, c.event_name_2, c.event_type_2,
       c.snap_CA, c.snap_TX, c.snap_WI
FROM stg_calendar c
WHERE NOT EXISTS (SELECT 1 FROM dim_date x WHERE x.d = c.d)
ORDER BY CAST(SUBSTRING(c.d, 3) AS UNSIGNED);

-- ---- 7.3 Store and product dimensions --------------------------------
-- Python loads the 30,490 attribute rows (item_id, dept_id, cat_id,
-- store_id, state_id) into stg_item_store; run the PART 8 checks first.
INSERT INTO dim_store (store_id, state_id)
SELECT DISTINCT s.store_id, s.state_id
FROM stg_item_store s
WHERE NOT EXISTS (SELECT 1 FROM dim_store x WHERE x.store_id = s.store_id)
ORDER BY s.store_id;

INSERT INTO dim_product (item_id, dept_id, cat_id)
SELECT DISTINCT s.item_id, s.dept_id, s.cat_id
FROM stg_item_store s
WHERE NOT EXISTS (SELECT 1 FROM dim_product x WHERE x.item_id = s.item_id)
ORDER BY s.item_id;

-- ---- 7.4 Sales: one batch (repeat per date range) --------------------
-- Python has just loaded one chunk into stg_sales_long. Parameters:
SET @first_d = 1;
SET @last_d  = 100;

LOAD DATA LOCAL INFILE 'sales_long_d0001_d0100.csv'
INTO TABLE stg_sales_long
CHARACTER SET utf8mb4
FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"'
LINES TERMINATED BY '\n'
IGNORE 1 LINES
(d_num, store_id, item_id, units_sold);

-- Run the PART 8 stg_sales_long checks. Only continue if they pass.

INSERT INTO etl_load_audit
    (target_table, batch_label, first_date_key, last_date_key, rows_staged)
SELECT 'fact_sales', CONCAT('d_', @first_d, '-d_', @last_d), @first_d, @last_d, COUNT(*)
FROM stg_sales_long;
SET @load_id = LAST_INSERT_ID();

START TRANSACTION;

INSERT INTO fact_sales (date_key, store_key, product_key, units_sold)
SELECT st.d_num, s.store_key, p.product_key, st.units_sold
FROM stg_sales_long st
JOIN dim_store   s ON s.store_id = st.store_id
JOIN dim_product p ON p.item_id  = st.item_id
WHERE st.d_num BETWEEN @first_d AND @last_d
ORDER BY st.d_num, s.store_key, p.product_key;
SET @rows_published = ROW_COUNT();

-- The orchestrator compares @rows_published to rows_staged. If they differ
-- (an INNER JOIN silently drops unmapped rows), run ROLLBACK instead.
COMMIT;

UPDATE etl_load_audit
SET rows_published = @rows_published, status = 'COMPLETED', finished_at = NOW()
WHERE load_id = @load_id;

TRUNCATE TABLE stg_sales_long;

-- To redo a batch that was committed by mistake:
-- DELETE FROM fact_sales WHERE date_key BETWEEN @first_d AND @last_d;

-- ---- 7.5 Prices: one store per batch ---------------------------------
-- Python loads sell_prices.csv into stg_sell_prices (all stores). Run the
-- PART 8 stg_sell_prices checks, then publish store by store:
SET @store_id = 'CA_1';

INSERT INTO fact_prices (store_key, product_key, wm_yr_wk, sell_price)
SELECT s.store_key, p.product_key, sp.wm_yr_wk, sp.sell_price
FROM stg_sell_prices sp
JOIN dim_store   s ON s.store_id = sp.store_id
JOIN dim_product p ON p.item_id  = sp.item_id
WHERE sp.store_id = @store_id
ORDER BY p.product_key, sp.wm_yr_wk;
-- (repeat for each of the 10 stores, logging each batch in etl_load_audit,
--  then TRUNCATE TABLE stg_sell_prices)

-- ---- 7.6 Restore settings and refresh statistics ---------------------
SET SESSION foreign_key_checks = 1;
SET GLOBAL  innodb_flush_log_at_trx_commit = 1;
ANALYZE TABLE dim_week, dim_date, dim_store, dim_product, fact_sales, fact_prices;
*/


-- =====================================================================
-- PART 8: STAGING CHECKS (run BEFORE publishing; they confirm the data
-- fits the column types and the assumptions behind the CHECK constraints)
-- (commented out: remove the comment delimiters to run)
-- =====================================================================
/*
-- ---- 8.1 stg_calendar -------------------------------------------------
-- Rows and distinct days: both expected 1969
SELECT COUNT(*) AS rows_total, COUNT(DISTINCT d) AS distinct_d,
       COUNT(DISTINCT calendar_date) AS distinct_dates FROM stg_calendar;
-- d format: expected 0
SELECT COUNT(*) AS bad_d_format FROM stg_calendar WHERE d NOT REGEXP '^d_[0-9]+$';
-- Domain checks: all expected 0
SELECT SUM(wday NOT BETWEEN 1 AND 7)  AS bad_wday,
       SUM(`month` NOT BETWEEN 1 AND 12) AS bad_month,
       SUM(snap_CA NOT IN (0,1) OR snap_TX NOT IN (0,1) OR snap_WI NOT IN (0,1)) AS bad_snap,
       SUM((event_name_1 IS NULL) <> (event_type_1 IS NULL)) AS event1_not_paired,
       SUM((event_name_2 IS NULL) <> (event_type_2 IS NULL)) AS event2_not_paired,
       SUM(event_name_2 IS NOT NULL AND event_name_1 IS NULL) AS event2_without_event1
FROM stg_calendar;
-- Value ranges against the target column types
SELECT MIN(wm_yr_wk) AS min_week, MAX(wm_yr_wk) AS max_week,           -- limit 65535
       MAX(CHAR_LENGTH(d)) AS max_len_d,                               -- limit 8
       MAX(CHAR_LENGTH(weekday)) AS max_len_weekday,                   -- limit 9
       MAX(CHAR_LENGTH(event_name_1)) AS max_len_event_name_1,         -- limit 50
       MAX(CHAR_LENGTH(event_name_2)) AS max_len_event_name_2,         -- limit 50
       MAX(CHAR_LENGTH(event_type_1)) AS max_len_event_type_1,         -- limit 20
       MAX(CHAR_LENGTH(event_type_2)) AS max_len_event_type_2          -- limit 20
FROM stg_calendar;
-- Contiguous days (expected 0 rows): date must advance one day per d number
SELECT a.d, a.calendar_date, b.d AS next_d, b.calendar_date AS next_date
FROM stg_calendar a
JOIN stg_calendar b ON CAST(SUBSTRING(b.d, 3) AS UNSIGNED) = CAST(SUBSTRING(a.d, 3) AS UNSIGNED) + 1
WHERE b.calendar_date <> DATE_ADD(a.calendar_date, INTERVAL 1 DAY)
LIMIT 20;

-- ---- 8.2 stg_item_store -----------------------------------------------
-- Expected: 30490 rows, 30490 distinct item-store pairs, 3049 items,
-- 10 stores, 7 departments, 3 categories
SELECT COUNT(*) AS rows_total,
       COUNT(DISTINCT item_id, store_id) AS distinct_pairs,
       COUNT(DISTINCT item_id)  AS items,
       COUNT(DISTINCT store_id) AS stores,
       COUNT(DISTINCT dept_id)  AS departments,
       COUNT(DISTINCT cat_id)   AS categories
FROM stg_item_store;
-- Each item must have exactly one department and category (expected 0 rows)
SELECT item_id FROM stg_item_store
GROUP BY item_id HAVING COUNT(DISTINCT dept_id, cat_id) > 1 LIMIT 20;
-- Each store must have exactly one state (expected 0 rows)
SELECT store_id FROM stg_item_store
GROUP BY store_id HAVING COUNT(DISTINCT state_id) > 1 LIMIT 20;
-- Every item must appear in every store (expected 0 rows)
SELECT item_id, COUNT(*) AS store_count FROM stg_item_store
GROUP BY item_id HAVING COUNT(*) <> 10 LIMIT 20;
-- Naming conventions behind the CHECK constraints (all expected 0)
SELECT SUM(LEFT(store_id, 2) <> state_id) AS store_state_mismatch,
       SUM(LEFT(item_id, CHAR_LENGTH(dept_id)) <> dept_id) AS item_dept_mismatch,
       SUM(LEFT(dept_id, CHAR_LENGTH(cat_id))  <> cat_id)  AS dept_cat_mismatch
FROM stg_item_store;
-- Lengths against target types (limits: store_id 10, item_id 20, dept/cat 20, state 2)
SELECT MAX(CHAR_LENGTH(store_id)) AS max_store_id, MAX(CHAR_LENGTH(item_id)) AS max_item_id,
       MAX(CHAR_LENGTH(dept_id))  AS max_dept_id,  MAX(CHAR_LENGTH(cat_id))  AS max_cat_id,
       MAX(CHAR_LENGTH(state_id)) AS max_state_id
FROM stg_item_store;

-- ---- 8.3 stg_sales_long (one batch; set @first_d / @last_d first) -----
-- Row count: expected (last_d - first_d + 1) x 30490
SELECT COUNT(*) AS staged_rows, (@last_d - @first_d + 1) * 30490 AS expected_rows,
       COUNT(*) = (@last_d - @first_d + 1) * 30490 AS is_match
FROM stg_sales_long;
-- Days outside the batch (expected 0)
SELECT COUNT(*) AS days_out_of_range FROM stg_sales_long WHERE d_num NOT BETWEEN @first_d AND @last_d;
-- Duplicates on the natural key (expected 0 rows)
SELECT d_num, store_id, item_id, COUNT(*) AS n FROM stg_sales_long
GROUP BY d_num, store_id, item_id HAVING COUNT(*) > 1 LIMIT 20;
-- Unmapped stores, items and dates (all expected 0)
SELECT
  (SELECT COUNT(*) FROM stg_sales_long st LEFT JOIN dim_store s ON s.store_id = st.store_id WHERE s.store_key IS NULL) AS unmapped_store,
  (SELECT COUNT(*) FROM stg_sales_long st LEFT JOIN dim_product p ON p.item_id = st.item_id WHERE p.product_key IS NULL) AS unmapped_item,
  (SELECT COUNT(*) FROM stg_sales_long st LEFT JOIN dim_date d ON d.date_key = st.d_num WHERE d.date_key IS NULL) AS unmapped_date;
-- Units against SMALLINT UNSIGNED (limit 65535; negatives must be 0)
SELECT MIN(units_sold) AS min_units, MAX(units_sold) AS max_units,
       SUM(units_sold < 0) AS negative_units, SUM(units_sold > 65535) AS over_limit
FROM stg_sales_long;
-- Control totals for this batch: compare with the totals Python computed
-- from the source CSV for the same day columns
SELECT d_num, SUM(units_sold) AS total_units FROM stg_sales_long GROUP BY d_num ORDER BY d_num;

-- ---- 8.4 stg_sell_prices ----------------------------------------------
-- Expected row count 6841121
SELECT COUNT(*) AS staged_rows, COUNT(*) = 6841121 AS is_match FROM stg_sell_prices;
-- Duplicates on the natural key (expected 0 rows)
SELECT store_id, item_id, wm_yr_wk, COUNT(*) AS n FROM stg_sell_prices
GROUP BY store_id, item_id, wm_yr_wk HAVING COUNT(*) > 1 LIMIT 20;
-- Price fit against DECIMAL(6,2): range, non-positive, more than 2 decimals
SELECT MIN(sell_price) AS min_price, MAX(sell_price) AS max_price,      -- limit 9999.99
       SUM(sell_price <= 0) AS non_positive,                            -- expected 0
       SUM(sell_price <> ROUND(sell_price, 2)) AS more_than_2_decimals  -- expected 0
FROM stg_sell_prices;
-- Unmapped keys (all expected 0)
SELECT
  (SELECT COUNT(*) FROM stg_sell_prices sp LEFT JOIN dim_store s ON s.store_id = sp.store_id WHERE s.store_key IS NULL) AS unmapped_store,
  (SELECT COUNT(*) FROM stg_sell_prices sp LEFT JOIN dim_product p ON p.item_id = sp.item_id WHERE p.product_key IS NULL) AS unmapped_item,
  (SELECT COUNT(*) FROM stg_sell_prices sp LEFT JOIN dim_week w ON w.wm_yr_wk = sp.wm_yr_wk WHERE w.wm_yr_wk IS NULL) AS unmapped_week;
*/


-- =====================================================================
-- PART 9: POST-LOAD VALIDATION SUITE
-- (commented out: remove the comment delimiters to run; the fact-table
--  queries scan large tables and can take minutes)
-- =====================================================================
/*
-- ---- 9.1 Row counts ----------------------------------------------------
SELECT 'dim_week' AS table_name, COUNT(*) AS actual_rows, 282 AS expected_rows, COUNT(*) = 282 AS is_match FROM dim_week
UNION ALL SELECT 'dim_date',    COUNT(*), 1969,     COUNT(*) = 1969     FROM dim_date
UNION ALL SELECT 'dim_store',   COUNT(*), 10,       COUNT(*) = 10       FROM dim_store
UNION ALL SELECT 'dim_product', COUNT(*), 3049,     COUNT(*) = 3049     FROM dim_product
UNION ALL SELECT 'fact_sales',  COUNT(*), 59181090, COUNT(*) = 59181090 FROM fact_sales
UNION ALL SELECT 'fact_prices', COUNT(*), 6841121,  COUNT(*) = 6841121  FROM fact_prices;

-- ---- 9.2 Primary keys --------------------------------------------------
-- Every star-schema table must have a primary key (expected 0 rows)
SELECT t.TABLE_NAME
FROM information_schema.TABLES t
WHERE t.TABLE_SCHEMA = DATABASE() AND t.TABLE_TYPE = 'BASE TABLE'
  AND t.TABLE_NAME NOT LIKE 'stg%'
  AND NOT EXISTS (SELECT 1 FROM information_schema.TABLE_CONSTRAINTS c
                  WHERE c.TABLE_SCHEMA = t.TABLE_SCHEMA AND c.TABLE_NAME = t.TABLE_NAME
                    AND c.CONSTRAINT_TYPE = 'PRIMARY KEY');
-- Duplicates on the key columns of each fact table (expected 0 rows).
-- Primary keys guarantee this; run once if checks were ever disabled.
SELECT date_key, store_key, product_key, COUNT(*) AS n FROM fact_sales
GROUP BY date_key, store_key, product_key HAVING COUNT(*) > 1 LIMIT 20;
SELECT store_key, product_key, wm_yr_wk, COUNT(*) AS n FROM fact_prices
GROUP BY store_key, product_key, wm_yr_wk HAVING COUNT(*) > 1 LIMIT 20;
-- Natural-key duplicates in the dimensions (expected 0 rows each)
SELECT item_id, COUNT(*) AS n FROM dim_product GROUP BY item_id HAVING COUNT(*) > 1;
SELECT store_id, COUNT(*) AS n FROM dim_store GROUP BY store_id HAVING COUNT(*) > 1;
SELECT d, COUNT(*) AS n FROM dim_date GROUP BY d HAVING COUNT(*) > 1;

-- ---- 9.3 Foreign keys: constraints exist and are enforced ---------------
-- Expected 7 rows: 1 on dim_date, 3 on fact_sales, 3 on fact_prices
SELECT TABLE_NAME, CONSTRAINT_NAME, COLUMN_NAME, REFERENCED_TABLE_NAME, REFERENCED_COLUMN_NAME
FROM information_schema.KEY_COLUMN_USAGE
WHERE TABLE_SCHEMA = DATABASE() AND REFERENCED_TABLE_NAME IS NOT NULL
ORDER BY TABLE_NAME, CONSTRAINT_NAME;
-- Session flags must be back to normal (all 1 except sql_log_bin as you set it)
SELECT @@foreign_key_checks AS foreign_key_checks, @@unique_checks AS unique_checks,
       @@innodb_flush_log_at_trx_commit AS flush_log_at_commit;

-- ---- 9.4 Foreign keys: orphan rows (all expected 0) ---------------------
-- These are mandatory if foreign_key_checks was 0 during any load.
SELECT 'dim_date.wm_yr_wk -> dim_week' AS relationship, COUNT(*) AS orphan_rows
FROM dim_date d WHERE NOT EXISTS (SELECT 1 FROM dim_week w WHERE w.wm_yr_wk = d.wm_yr_wk)
UNION ALL
SELECT 'fact_sales.date_key -> dim_date', COUNT(*)
FROM fact_sales f WHERE NOT EXISTS (SELECT 1 FROM dim_date d WHERE d.date_key = f.date_key)
UNION ALL
SELECT 'fact_sales.store_key -> dim_store', COUNT(*)
FROM fact_sales f WHERE NOT EXISTS (SELECT 1 FROM dim_store s WHERE s.store_key = f.store_key)
UNION ALL
SELECT 'fact_sales.product_key -> dim_product', COUNT(*)
FROM fact_sales f WHERE NOT EXISTS (SELECT 1 FROM dim_product p WHERE p.product_key = f.product_key)
UNION ALL
SELECT 'fact_prices.store_key -> dim_store', COUNT(*)
FROM fact_prices x WHERE NOT EXISTS (SELECT 1 FROM dim_store s WHERE s.store_key = x.store_key)
UNION ALL
SELECT 'fact_prices.product_key -> dim_product', COUNT(*)
FROM fact_prices x WHERE NOT EXISTS (SELECT 1 FROM dim_product p WHERE p.product_key = x.product_key)
UNION ALL
SELECT 'fact_prices.wm_yr_wk -> dim_week', COUNT(*)
FROM fact_prices x WHERE NOT EXISTS (SELECT 1 FROM dim_week w WHERE w.wm_yr_wk = x.wm_yr_wk);

-- ---- 9.5 Missing relationships ------------------------------------------
-- Series completeness: expected 30490 series, each with exactly 1941 days
SELECT COUNT(*) AS series_count FROM (SELECT 1 FROM fact_sales GROUP BY store_key, product_key) x;
SELECT store_key, product_key, COUNT(*) AS days_loaded FROM fact_sales
GROUP BY store_key, product_key HAVING COUNT(*) <> 1941 LIMIT 20;           -- expected 0 rows
-- Day coverage: loaded range must be 1..1941, no gaps (expected 0 rows)
SELECT MIN(date_key) AS first_day, MAX(date_key) AS last_day FROM fact_sales;
SELECT d.date_key FROM dim_date d
WHERE d.date_key <= 1941
  AND NOT EXISTS (SELECT 1 FROM fact_sales f WHERE f.date_key = d.date_key);
-- Dimension members without any sales (expected 0 rows each)
SELECT p.product_key, p.item_id FROM dim_product p
WHERE NOT EXISTS (SELECT 1 FROM fact_sales f WHERE f.product_key = p.product_key);
SELECT s.store_key, s.store_id FROM dim_store s
WHERE NOT EXISTS (SELECT 1 FROM fact_sales f WHERE f.store_key = s.store_key);
-- Price rows for store-item pairs that have no sales series (expected 0)
SELECT COUNT(*) AS priced_pairs_without_sales FROM fact_prices x
WHERE NOT EXISTS (SELECT 1 FROM fact_sales f
                  WHERE f.store_key = x.store_key AND f.product_key = x.product_key);
-- Sales with units > 0 but no price row (expected 0; any rows mean the
-- estimated sales value understates those units)
SELECT COUNT(*) AS rows_with_units_no_price, COALESCE(SUM(f.units_sold), 0) AS units_no_price
FROM fact_sales f
JOIN dim_date d ON d.date_key = f.date_key
LEFT JOIN fact_prices p
       ON p.store_key = f.store_key AND p.product_key = f.product_key AND p.wm_yr_wk = d.wm_yr_wk
WHERE f.units_sold > 0 AND p.sell_price IS NULL;
-- Calendar contiguity in the final dimension (expected 0 rows)
SELECT a.date_key FROM dim_date a
JOIN dim_date b ON b.date_key = a.date_key + 1
WHERE b.calendar_date <> DATE_ADD(a.calendar_date, INTERVAL 1 DAY);

-- ---- 9.6 Data-type fit on loaded data -----------------------------------
SELECT MAX(units_sold) AS max_units_sold, 65535 AS column_limit FROM fact_sales;
SELECT MIN(sell_price) AS min_price, MAX(sell_price) AS max_price, 9999.99 AS column_limit FROM fact_prices;
SELECT MIN(wm_yr_wk) AS min_week, MAX(wm_yr_wk) AS max_week FROM dim_week;

-- ---- 9.7 Control totals (compare with totals computed in Python) --------
SELECT SUM(units_sold) AS total_units FROM fact_sales;
SELECT date_key, SUM(units_sold) AS total_units FROM fact_sales GROUP BY date_key ORDER BY date_key;
SELECT COUNT(*) AS price_rows, SUM(sell_price) AS price_sum FROM fact_prices;

-- ---- 9.8 Refresh optimizer statistics (run once after loading) ----------
ANALYZE TABLE dim_week, dim_date, dim_store, dim_product, fact_sales, fact_prices;

-- ---- 9.9 Smoke test of the views (filtered, fast) ------------------------
SELECT * FROM vw_weekly_store_category WHERE wm_yr_wk = 11101 LIMIT 20;
SELECT * FROM vw_sales_enriched WHERE date_key = 1 LIMIT 20;
*/

-- =====================================================================
-- END OF FILE
-- =====================================================================
