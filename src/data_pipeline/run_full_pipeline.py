from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime

import mysql.connector

from etl_audit import Audit
from etl_checks import EtlError
from etl_config import (
    PROJECT_ROOT,
    LOG_DIR,
    REPORT_DIR,
    TMP_DIR,
    SALES_EVAL_CSV,
    PRICES_CSV,
    load_db_settings,
)
from etl_db import (
    acquire_etl_lock,
    connect,
    preflight,
    safe_rollback,
)
from etl_dimensions import run_dimensions
from etl_sales import run_sales
from etl_prices import run_prices
from sql_runner import execute_sql_file
from run_rca_report import generate_report


log = logging.getLogger("etl.full_pipeline")

DATABASE_DIR = PROJECT_ROOT / "database"


# ==========================================================
# DATABASE OBJECT CREATION
# ==========================================================

CREATE_SQL = [
    "create_rca_weekly_analysis.sql",
    "create_rca_weekly_summary.sql",
    "create_rca_product.sql",
    "create_rca_category_contribution.sql",
    "create_rca_store_contribution.sql",
    "create_rca_category_breadth.sql",
    "create_rca_store_breadth.sql",
    "create_rca_product_breadth.sql",
    "create_rca_investigation_findings.sql",
    "create_rca_investigation_summary_view.sql",
]


# ==========================================================
# RCA POPULATION ORDER
# ==========================================================

RCA_POPULATE_SQL = [
    "populate_rca_weekly_analysis.sql",
    "populate_rca_category_contribution.sql",
    "populate_rca_store.sql",
    "populate_rca_product.sql",
    "populate_rca_category_breadth.sql",
    "populate_rca_store_breadth.sql",
    "populate_rca_product_breadth.sql",
    "populate_rca_weekly_summary.sql",
    "populate_rca_category_findings.sql",
    "populate_rca_store_findings.sql",
    "populate_rca_product_findings.sql",
]


# ==========================================================
# LOGGING
# ==========================================================

def setup_logging(level: str) -> str:

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)

    log_path = LOG_DIR / (
        f"full_pipeline_{datetime.now():%Y%m%d_%H%M%S}.log"
    )

    formatter = logging.Formatter(
        "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
    )

    root = logging.getLogger()
    root.setLevel(level.upper())

    logging.getLogger("mysql.connector").setLevel(logging.WARNING)

    for handler in root.handlers[:]:
        root.removeHandler(handler)
        handler.close()

    for handler in (
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(log_path, encoding="utf-8"),
    ):
        handler.setFormatter(formatter)
        root.addHandler(handler)

    return str(log_path)


# ==========================================================
# SQL HELPERS
# ==========================================================

def execute_database_script(conn, filename: str) -> None:

    path = DATABASE_DIR / filename

    log.info("Running SQL: %s", filename)

    execute_sql_file(conn, path)


def fetch_one(conn, sql: str, params=()):

    cursor = conn.cursor()

    try:
        cursor.execute(sql, params)
        return cursor.fetchone()

    finally:
        cursor.close()


def fetch_scalar(conn, sql: str, params=()):

    row = fetch_one(conn, sql, params)

    return None if row is None else row[0]


# ==========================================================
# STAGE 7 VALIDATION
# ==========================================================

def validate_product_category_wbr(conn) -> None:

    weekly_count = fetch_scalar(
        conn,
        "SELECT COUNT(*) FROM wbr_weekly_summary",
    )

    product_count = fetch_scalar(
        conn,
        "SELECT COUNT(*) FROM wbr_product_summary",
    )

    category_count = fetch_scalar(
        conn,
        "SELECT COUNT(*) FROM wbr_category_summary",
    )

    weekly_weeks = fetch_scalar(
        conn,
        "SELECT COUNT(DISTINCT wm_yr_wk) FROM wbr_weekly_summary",
    )

    product_weeks = fetch_scalar(
        conn,
        "SELECT COUNT(DISTINCT wm_yr_wk) FROM wbr_product_summary",
    )

    category_weeks = fetch_scalar(
        conn,
        "SELECT COUNT(DISTINCT wm_yr_wk) FROM wbr_category_summary",
    )

    log.info(
        "Stage 7 counts: weekly=%s product=%s category=%s",
        weekly_count,
        product_count,
        category_count,
    )

    if not weekly_count or not product_count or not category_count:
        raise EtlError(
            "Stage 7 validation failed: one or more WBR tables are empty."
        )

    if not (
        weekly_weeks == product_weeks == category_weeks
    ):
        raise EtlError(
            "Stage 7 validation failed: week coverage differs. "
            f"weekly={weekly_weeks}, product={product_weeks}, "
            f"category={category_weeks}."
        )

    # Missing product weeks.

    missing_product_weeks = fetch_scalar(
        conn,
        """
        SELECT COUNT(*)
        FROM wbr_weekly_summary w
        LEFT JOIN (
            SELECT DISTINCT wm_yr_wk
            FROM wbr_product_summary
        ) p ON p.wm_yr_wk = w.wm_yr_wk
        WHERE p.wm_yr_wk IS NULL
        """,
    )

    # Missing category weeks.

    missing_category_weeks = fetch_scalar(
        conn,
        """
        SELECT COUNT(*)
        FROM wbr_weekly_summary w
        LEFT JOIN (
            SELECT DISTINCT wm_yr_wk
            FROM wbr_category_summary
        ) c ON c.wm_yr_wk = w.wm_yr_wk
        WHERE c.wm_yr_wk IS NULL
        """,
    )

    if missing_product_weeks or missing_category_weeks:
        raise EtlError(
            "Stage 7 validation failed: missing week keys. "
            f"product={missing_product_weeks}, "
            f"category={missing_category_weeks}."
        )

    # Product reconciliation.

    product_mismatches = fetch_scalar(
        conn,
        """
        SELECT COUNT(*)
        FROM wbr_weekly_summary w
        INNER JOIN (
            SELECT
                wm_yr_wk,
                SUM(total_sales_records) AS sales_records,
                SUM(total_units_sold) AS units_sold,
                SUM(estimated_sales_value) AS estimated_sales_value
            FROM wbr_product_summary
            GROUP BY wm_yr_wk
        ) p ON p.wm_yr_wk = w.wm_yr_wk
        WHERE
            w.total_sales_records <> p.sales_records
            OR w.total_units_sold <> p.units_sold
            OR w.estimated_sales_value <> p.estimated_sales_value
        """,
    )

    if product_mismatches:
        raise EtlError(
            "Stage 7 validation failed: product totals do not reconcile "
            f"with weekly WBR. Mismatched weeks={product_mismatches}."
        )

    # Category reconciliation.

    category_mismatches = fetch_scalar(
        conn,
        """
        SELECT COUNT(*)
        FROM wbr_weekly_summary w
        INNER JOIN (
            SELECT
                wm_yr_wk,
                SUM(total_sales_records) AS sales_records,
                SUM(total_units_sold) AS units_sold,
                SUM(estimated_sales_value) AS estimated_sales_value
            FROM wbr_category_summary
            GROUP BY wm_yr_wk
        ) c ON c.wm_yr_wk = w.wm_yr_wk
        WHERE
            w.total_sales_records <> c.sales_records
            OR w.total_units_sold <> c.units_sold
            OR w.estimated_sales_value <> c.estimated_sales_value
        """,
    )

    if category_mismatches:
        raise EtlError(
            "Stage 7 validation failed: category totals do not reconcile "
            f"with weekly WBR. Mismatched weeks={category_mismatches}."
        )

    # Product price accounting.

    product_price_errors = fetch_scalar(
        conn,
        """
        SELECT COALESCE(SUM(
            CASE
                WHEN priced_sales_records IS NULL
                  OR unpriced_sales_records IS NULL
                  OR total_sales_records IS NULL
                  OR priced_units_sold IS NULL
                  OR unpriced_units_sold IS NULL
                  OR total_units_sold IS NULL
                  OR priced_sales_records + unpriced_sales_records
                     <> total_sales_records
                  OR priced_units_sold + unpriced_units_sold
                     <> total_units_sold
                THEN 1
                ELSE 0
            END
        ), 0)
        FROM wbr_product_summary
        """,
    )

    if product_price_errors:
        raise EtlError(
            "Stage 7 validation failed: product priced/unpriced "
            f"accounting errors={product_price_errors}."
        )

    # Category price accounting.

    category_price_errors = fetch_scalar(
        conn,
        """
        SELECT COALESCE(SUM(
            CASE
                WHEN priced_sales_records IS NULL
                  OR unpriced_sales_records IS NULL
                  OR total_sales_records IS NULL
                  OR priced_units_sold IS NULL
                  OR unpriced_units_sold IS NULL
                  OR total_units_sold IS NULL
                  OR priced_sales_records + unpriced_sales_records
                     <> total_sales_records
                  OR priced_units_sold + unpriced_units_sold
                     <> total_units_sold
                THEN 1
                ELSE 0
            END
        ), 0)
        FROM wbr_category_summary
        """,
    )

    if category_price_errors:
        raise EtlError(
            "Stage 7 validation failed: category priced/unpriced "
            f"accounting errors={category_price_errors}."
        )

    log.info(
        "Stage 7 validation PASSED: weeks=%s, "
        "product mismatches=0, category mismatches=0, "
        "product price errors=0, category price errors=0.",
        weekly_weeks,
    )


# ==========================================================
# WEEKLY WBR REBUILD
# ==========================================================

def rebuild_weekly_wbr(conn) -> None:

    log.info("Starting weekly WBR rebuild.")

    try:

        execute_database_script(
            conn,
            "rebuild_wbr_weekly_stage1.sql",
        )

        execute_database_script(
            conn,
            "rebuild_wbr_weekly_stage2.sql",
        )

    except Exception:
        safe_rollback(conn)
        raise

    log.info("Weekly WBR rebuild completed.")


# ==========================================================
# PRODUCT/CATEGORY WBR REBUILD
# ==========================================================

def rebuild_product_category_wbr(conn) -> None:

    log.info("Starting product/category WBR rebuild.")

    try:

        execute_database_script(
            conn,
            "stage7_product_category_wbr.sql",
        )

        validate_product_category_wbr(conn)

        conn.commit()

    except Exception:

        safe_rollback(conn)

        log.exception(
            "Product/category WBR rebuild failed. Transaction rolled back."
        )

        raise

    log.info("Product/category WBR rebuild committed successfully.")


# ==========================================================
# RCA OBJECT CREATION AND POPULATION
# ==========================================================

def create_rca_objects(conn) -> None:

    for filename in CREATE_SQL:
        execute_database_script(conn, filename)


def populate_rca(conn) -> None:

    for filename in RCA_POPULATE_SQL:
        execute_database_script(conn, filename)


# ==========================================================
# RCA VALIDATION
# ==========================================================

def validate_rca_outputs(conn) -> None:

    analysis_count = fetch_scalar(
        conn,
        "SELECT COUNT(*) FROM rca_weekly_analysis",
    )

    summary_count = fetch_scalar(
        conn,
        "SELECT COUNT(*) FROM rca_weekly_summary",
    )

    significant_count = fetch_scalar(
        conn,
        """
        SELECT COUNT(*)
        FROM rca_weekly_analysis
        WHERE analysis_status = 'SIGNIFICANT_DECLINE'
        """,
    )

    finding_count = fetch_scalar(
        conn,
        "SELECT COUNT(*) FROM rca_investigation_findings",
    )

    # Missing breadth records.

    missing_breadth_count = fetch_scalar(
        conn,
        """
        SELECT COUNT(*)
        FROM rca_weekly_analysis a
        LEFT JOIN rca_category_breadth c
            ON c.wm_yr_wk = a.wm_yr_wk
        LEFT JOIN rca_store_breadth s
            ON s.wm_yr_wk = a.wm_yr_wk
        LEFT JOIN rca_product_breadth p
            ON p.wm_yr_wk = a.wm_yr_wk
        WHERE c.wm_yr_wk IS NULL
           OR s.wm_yr_wk IS NULL
           OR p.wm_yr_wk IS NULL
        """,
    )

    # Weekly units reconciliation.

    mismatch_count = fetch_scalar(
        conn,
        """
        SELECT COUNT(*)
        FROM rca_weekly_summary r
        LEFT JOIN rca_weekly_analysis a
            ON a.wm_yr_wk = r.wm_yr_wk
        LEFT JOIN rca_category_breadth c
            ON c.wm_yr_wk = r.wm_yr_wk
        LEFT JOIN rca_store_breadth s
            ON s.wm_yr_wk = r.wm_yr_wk
        LEFT JOIN rca_product_breadth p
            ON p.wm_yr_wk = r.wm_yr_wk
        WHERE a.wm_yr_wk IS NULL
           OR c.wm_yr_wk IS NULL
           OR s.wm_yr_wk IS NULL
           OR p.wm_yr_wk IS NULL
           OR r.units_change <> a.units_change
           OR r.units_change <> c.net_units_change
           OR r.units_change <> s.net_units_change
           OR r.units_change <> p.net_units_change
        """,
    )

    # Duplicate findings.

    duplicate_findings = fetch_scalar(
        conn,
        """
        SELECT COUNT(*)
        FROM (
            SELECT
                wm_yr_wk,
                finding_type,
                entity_key
            FROM rca_investigation_findings
            GROUP BY
                wm_yr_wk,
                finding_type,
                entity_key
            HAVING COUNT(*) > 1
        ) duplicates_found
        """,
    )

    # View validation.

    view_count = fetch_scalar(
        conn,
        "SELECT COUNT(*) FROM v_rca_investigation_summary",
    )

    log.info(
        "RCA validation: analysis=%s summary=%s significant=%s "
        "findings=%s missing_breadth=%s mismatches=%s "
        "duplicate_findings=%s view_rows=%s",
        analysis_count,
        summary_count,
        significant_count,
        finding_count,
        missing_breadth_count,
        mismatch_count,
        duplicate_findings,
        view_count,
    )

    if not analysis_count or not summary_count:
        raise EtlError(
            "RCA validation failed: weekly analysis or summary is empty."
        )

    if analysis_count != summary_count:
        raise EtlError(
            "RCA validation failed: weekly analysis and summary "
            "row counts differ."
        )

    if not significant_count:
        raise EtlError(
            "RCA validation failed: no significant decline weeks "
            "were identified."
        )

    if not finding_count:
        raise EtlError(
            "RCA validation failed: investigation findings table is empty."
        )

    if missing_breadth_count:
        raise EtlError(
            "RCA validation failed: "
            f"{missing_breadth_count} analysis week(s) are missing "
            "category/store/product breadth records."
        )

    if mismatch_count:
        raise EtlError(
            "RCA validation failed: "
            f"{mismatch_count} weekly reconciliation mismatch(es)."
        )

    if duplicate_findings:
        raise EtlError(
            "RCA validation failed: "
            f"{duplicate_findings} duplicate finding group(s)."
        )

    if not view_count:
        raise EtlError(
            "RCA validation failed: investigation summary view "
            "returned no rows."
        )

    log.info("RCA validation passed.")


# ==========================================================
# RCA TRANSACTION
# ==========================================================

def refresh_rca_transaction(conn) -> None:
    """
    Populate and validate all RCA tables in one transaction.

    CREATE/VIEW operations are performed before this function.
    Population SQL files must not contain START TRANSACTION or COMMIT.
    """

    log.info("Starting atomic RCA refresh.")

    try:

        conn.start_transaction()

        populate_rca(conn)

        validate_rca_outputs(conn)

        conn.commit()

        log.info(
            "RCA refresh committed successfully."
        )

    except Exception:

        safe_rollback(conn)

        log.exception(
            "RCA refresh failed. Transaction rolled back."
        )

        raise


# ==========================================================
# MAIN PIPELINE
# ==========================================================

def run_pipeline(mode: str) -> int:

    settings = load_db_settings()
    conn = None

    try:

        # --------------------------------------------------
        # 1. DATABASE CONNECTION
        # --------------------------------------------------

        conn = connect(settings)

        log.info(
            "Connected to database: %s",
            settings.database,
        )

        acquire_etl_lock(conn)

        log.info("Pipeline lock acquired.")

        preflight(conn, settings.database)

        audit = Audit(conn)

        # --------------------------------------------------
        # 2. FULL REBUILD MODE
        # --------------------------------------------------

        if mode == "full-rebuild":

            log.warning("FULL REBUILD MODE STARTED.")

            audit.mark_stale_started()

            # DIMENSIONS

            log.info("Starting dimensions ETL.")

            dimensions_result = run_dimensions(
                conn,
                audit,
            )

            log.info(
                "Dimensions result: %s",
                dimensions_result,
            )

            # SALES

            log.info("Starting sales ETL.")

            sales_result = run_sales(
                conn,
                audit,
                SALES_EVAL_CSV,
                TMP_DIR,
                batch_days=50,
            )

            log.info(
                "Sales result: %s",
                sales_result,
            )

            # PRICES

            log.info("Starting prices ETL.")

            prices_result = run_prices(
                conn,
                audit,
                PRICES_CSV,
            )

            log.info(
                "Prices result: %s",
                prices_result,
            )

            # WEEKLY WBR

            rebuild_weekly_wbr(conn)

            # PRODUCT/CATEGORY WBR

            rebuild_product_category_wbr(conn)

            log.info(
                "ETL and WBR rebuild completed."
            )

        # --------------------------------------------------
        # 3. REFRESH MODE
        # --------------------------------------------------

        elif mode == "refresh":

            log.info(
                "REFRESH MODE: Existing WBR summaries will be reused. "
                "Dimensions, sales and prices ETL will not run."
            )

        else:

            raise ValueError(
                f"Unsupported pipeline mode: {mode}"
            )

        # --------------------------------------------------
        # 4. CREATE RCA OBJECTS
        # --------------------------------------------------

        log.info(
            "Creating/verifying RCA database objects."
        )

        create_rca_objects(conn)

        # --------------------------------------------------
        # 5. RCA POPULATION AND VALIDATION
        # --------------------------------------------------

        refresh_rca_transaction(conn)

        # --------------------------------------------------
        # 6. GENERATE REPORTS
        # --------------------------------------------------

        log.info("Generating RCA reports.")

        generate_report(conn)

        # --------------------------------------------------
        # 7. AUDIT SUMMARY
        # --------------------------------------------------

        if mode == "full-rebuild":

            log.info(
                "ETL audit rows created during this run:"
            )

            for row in audit.run_summary():

                log.info(
                    "load_id=%s table=%s label=%s staged=%s "
                    "published=%s status=%s secs=%s",
                    *row,
                )

        # --------------------------------------------------
        # 8. SUCCESS
        # --------------------------------------------------

        log.info(
            "PIPELINE COMPLETED SUCCESSFULLY (mode=%s).",
            mode,
        )

        return 0

    except EtlError as exc:

        if conn is not None:
            safe_rollback(conn)

        log.error(
            "PIPELINE FAILED: %s",
            exc,
        )

        return 1

    except mysql.connector.Error as exc:

        if conn is not None:
            safe_rollback(conn)

        log.error(
            "DATABASE ERROR: %s",
            exc,
        )

        return 2

    except Exception:

        if conn is not None:
            safe_rollback(conn)

        log.exception(
            "UNEXPECTED PIPELINE FAILURE"
        )

        return 2

    finally:

        if conn is not None:

            try:

                conn.close()

                log.info(
                    "Database connection closed; pipeline lock released."
                )

            except Exception:
                pass


# ==========================================================
# COMMAND-LINE INTERFACE
# ==========================================================

def main(argv=None) -> int:

    parser = argparse.ArgumentParser(
        description=(
            "Automated WBR Reporting and Operations RCA Pipeline"
        )
    )

    parser.add_argument(
        "--mode",
        choices=("refresh", "full-rebuild"),
        default="refresh",
        help=(
            "refresh: reuse existing WBR summaries and refresh RCA; "
            "full-rebuild: run ETL, rebuild WBR, refresh RCA and reports."
        ),
    )

    parser.add_argument(
        "--log-level",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        default="INFO",
    )

    args = parser.parse_args(argv)

    log_path = setup_logging(
        args.log_level
    )

    log.info(
        "Log file: %s",
        log_path,
    )

    log.info(
        "Pipeline mode: %s",
        args.mode,
    )

    return run_pipeline(args.mode)


if __name__ == "__main__":
    sys.exit(main())
