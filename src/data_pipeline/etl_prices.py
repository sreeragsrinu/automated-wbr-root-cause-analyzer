"""
etl_prices.py
Stage 5: Sell Prices ETL

Source:
    data/raw/sell_prices.csv

Staging:
    stg_sell_prices

Target:
    fact_prices

Expected records:
    6,841,121

Publication is transactional:
    fact_prices + COMPLETED audit status commit together.
"""

from __future__ import annotations

import csv
import logging
from pathlib import Path

from etl_checks import CheckList, EtlError
from etl_config import (
    EXPECTED_MAX_WEEK,
    EXPECTED_MIN_WEEK,
    EXPECTED_ROWS,
)
from etl_db import (
    load_local_infile,
    safe_rollback,
    scalar,
)

log = logging.getLogger("etl.prices")

TARGET = "fact_prices"
LABEL = "all_prices"

EXPECTED_PRICE_ROWS = EXPECTED_ROWS["fact_prices"]

EXPECTED_HEADER = [
    "store_id",
    "item_id",
    "wm_yr_wk",
    "sell_price",
]


def validate_source(path: Path) -> None:
    """Validate source existence and exact CSV header."""

    if not path.is_file():
        raise EtlError(
            f"Prices source file not found: {path}"
        )

    if path.stat().st_size == 0:
        raise EtlError("Prices source file is empty.")

    try:
        with path.open(
            "r",
            encoding="utf-8-sig",
            newline="",
        ) as fh:

            reader = csv.reader(fh)
            header = next(reader, None)

    except (OSError, UnicodeError, csv.Error) as exc:
        raise EtlError(
            f"Could not inspect prices CSV: {exc}"
        ) from exc

    if header != EXPECTED_HEADER:
        raise EtlError(
            f"Invalid prices CSV header. "
            f"Expected {EXPECTED_HEADER}; received {header}"
        )

    log.info(
        "Prices source validated: %s",
        path.name,
    )


def verify_dimensions(conn) -> None:
    """Check required dimension tables before loading."""

    checks = CheckList("prices dimensions")

    cur = conn.cursor()

    try:
        for table, expected in (
            ("dim_store", 10),
            ("dim_product", 3049),
            ("dim_week", 282),
        ):

            actual = scalar(
                cur,
                f"SELECT COUNT(*) FROM {table}",
            )

            checks.expect_equal(
                f"{table} row count",
                actual,
                expected,
            )

    finally:
        cur.close()

    checks.raise_if_failed()


def verify_staging(conn) -> int:
    """Validate all staged prices before publication."""

    checks = CheckList("prices staging")

    cur = conn.cursor()

    try:

        row_count = scalar(
            cur,
            "SELECT COUNT(*) FROM stg_sell_prices",
        )

        checks.expect_equal(
            "staging row count",
            row_count,
            EXPECTED_PRICE_ROWS,
        )

        duplicate_groups = scalar(
            cur,
            """
            SELECT COUNT(*)
            FROM (
                SELECT store_id, item_id, wm_yr_wk
                FROM stg_sell_prices
                GROUP BY store_id, item_id, wm_yr_wk
                HAVING COUNT(*) > 1
            ) AS duplicates
            """,
        )

        checks.expect_zero(
            "duplicate store-product-week keys",
            duplicate_groups,
        )

        invalid_prices = scalar(
            cur,
            """
            SELECT COUNT(*)
            FROM stg_sell_prices
            WHERE sell_price IS NULL
               OR sell_price <= 0
               OR sell_price > 9999.99
               OR sell_price <> ROUND(sell_price, 2)
            """,
        )

        checks.expect_zero(
            "invalid prices",
            invalid_prices,
        )

        invalid_weeks = scalar(
            cur,
            """
            SELECT COUNT(*)
            FROM stg_sell_prices
            WHERE wm_yr_wk < %s
               OR wm_yr_wk > %s
            """,
            (
                EXPECTED_MIN_WEEK,
                EXPECTED_MAX_WEEK,
            ),
        )

        checks.expect_zero(
            "invalid week values",
            invalid_weeks,
        )

        week_count = scalar(
            cur,
            """
            SELECT COUNT(DISTINCT wm_yr_wk)
            FROM stg_sell_prices
            """,
        )

        checks.expect_equal(
            "distinct week count",
            week_count,
            282,
        )

        week_min = scalar(
            cur,
            "SELECT MIN(wm_yr_wk) FROM stg_sell_prices",
        )

        week_max = scalar(
            cur,
            "SELECT MAX(wm_yr_wk) FROM stg_sell_prices",
        )

        checks.expect_equal(
            "minimum week",
            week_min,
            EXPECTED_MIN_WEEK,
        )

        checks.expect_equal(
            "maximum week",
            week_max,
            EXPECTED_MAX_WEEK,
        )

        missing_stores = scalar(
            cur,
            """
            SELECT COUNT(*)
            FROM stg_sell_prices s
            LEFT JOIN dim_store d
                ON d.store_id = s.store_id
            WHERE d.store_key IS NULL
            """,
        )

        checks.expect_zero(
            "unmapped stores",
            missing_stores,
        )

        missing_products = scalar(
            cur,
            """
            SELECT COUNT(*)
            FROM stg_sell_prices s
            LEFT JOIN dim_product d
                ON d.item_id = s.item_id
            WHERE d.product_key IS NULL
            """,
        )

        checks.expect_zero(
            "unmapped products",
            missing_products,
        )

        missing_weeks = scalar(
            cur,
            """
            SELECT COUNT(*)
            FROM stg_sell_prices s
            LEFT JOIN dim_week d
                ON d.wm_yr_wk = s.wm_yr_wk
            WHERE d.wm_yr_wk IS NULL
            """,
        )

        checks.expect_zero(
            "unmapped weeks",
            missing_weeks,
        )

    finally:
        cur.close()

    checks.raise_if_failed()

    return int(row_count)


def publish_prices(conn, audit, rows_staged: int) -> int:
    """Insert validated staging records into fact_prices."""

    load_id = audit.start(
        TARGET,
        LABEL,
        rows_staged=rows_staged,
    )

    cur = conn.cursor()
    published = False

    try:

        cur.execute(
            """
            INSERT INTO fact_prices (
                store_key,
                product_key,
                wm_yr_wk,
                sell_price
            )
            SELECT
                d.store_key,
                p.product_key,
                w.wm_yr_wk,
                s.sell_price
            FROM stg_sell_prices s
            INNER JOIN dim_store d
                ON d.store_id = s.store_id
            INNER JOIN dim_product p
                ON p.item_id = s.item_id
            INNER JOIN dim_week w
                ON w.wm_yr_wk = s.wm_yr_wk
            """
        )

        inserted = cur.rowcount

        if inserted != EXPECTED_PRICE_ROWS:
            raise EtlError(
                f"Publication row mismatch: "
                f"inserted={inserted}, "
                f"expected={EXPECTED_PRICE_ROWS}"
            )

        audit.complete(
            load_id,
            inserted,
            note="Stage 5 prices publication completed.",
        )

        # Fact records and COMPLETED audit status
        # are committed atomically.
        conn.commit()

        published = True

        log.info(
            "Published %s price records.",
            inserted,
        )

        return int(inserted)

    except Exception as exc:

        if not published:

            safe_rollback(conn)

            audit.fail(
                load_id,
                str(exc),
            )

        raise

    finally:
        cur.close()


def run_prices(conn, audit, source_path: Path) -> dict:
    """Execute the complete Stage 5 prices pipeline."""

    source_path = Path(source_path)

    log.info("Starting Stage 5: Prices ETL.")

    validate_source(source_path)

    verify_dimensions(conn)

    # Check whether a previous complete run exists.
    if audit.is_completed(TARGET, LABEL):

        cur = conn.cursor()

        try:
            final_count = scalar(
                cur,
                "SELECT COUNT(*) FROM fact_prices",
            )
        finally:
            cur.close()

        if final_count != EXPECTED_PRICE_ROWS:
            raise EtlError(
                "Completed prices audit exists, but "
                f"fact_prices contains {final_count} rows; "
                f"expected {EXPECTED_PRICE_ROWS}. "
                "Manual investigation required."
            )

        log.info(
            "Prices ETL already completed and verified. Skipping."
        )

        return {
            "expected_rows": EXPECTED_PRICE_ROWS,
            "published_rows_this_run": 0,
            "published_rows_total": final_count,
            "status": "ALREADY_COMPLETED",
        }

    # Refuse to overwrite unfinished staging data.
    cur = conn.cursor()

    try:

        staging_count = scalar(
            cur,
            "SELECT COUNT(*) FROM stg_sell_prices",
        )

        fact_count = scalar(
            cur,
            "SELECT COUNT(*) FROM fact_prices",
        )

    finally:
        cur.close()

    if staging_count != 0:
        raise EtlError(
            f"Staging contains {staging_count} existing rows. "
            "Inspect the previous run before retrying. "
            "Staging was not modified."
        )

    if fact_count != 0:
        raise EtlError(
            f"fact_prices already contains {fact_count} rows "
            "without a matching completed audit. "
            "Refusing an unsafe reload."
        )

    # Repair stale STARTED audit records.
    audit.mark_stale_started()

    log.info("Loading prices CSV into staging.")

    loaded = load_local_infile(
        conn,
        "stg_sell_prices",
        source_path,
        """
        (store_id, item_id, wm_yr_wk, sell_price)
        """,
        ignore_lines=1,
    )

    log.info(
        "Prices staging load reported %s rows.",
        loaded,
    )

    if loaded != EXPECTED_PRICE_ROWS:
        raise EtlError(
            f"LOAD DATA row mismatch: "
            f"loaded={loaded}, "
            f"expected={EXPECTED_PRICE_ROWS}. "
            "Staging retained for inspection."
        )

    # Comprehensive validation.
    validated_rows = verify_staging(conn)

    log.info(
        "All prices staging validations passed."
    )

    # Transactional publication.
    published_rows = publish_prices(
        conn,
        audit,
        validated_rows,
    )

    # Staging cleanup occurs only after successful publication.
    cur = conn.cursor()

    try:

        cur.execute(
            "TRUNCATE TABLE stg_sell_prices"
        )

        conn.commit()

        log.info(
            "Prices staging table cleaned."
        )

    except Exception:

        # Publication has already committed.
        # A staging cleanup failure must not invalidate it.
        log.exception(
            "Prices published, but staging cleanup failed. "
            "Manual staging cleanup may be required."
        )

        try:
            conn.rollback()
        except Exception:
            pass

    finally:
        cur.close()

    # Independent final verification.
    cur = conn.cursor()

    try:

        final_count = scalar(
            cur,
            "SELECT COUNT(*) FROM fact_prices",
        )

    finally:
        cur.close()

    if final_count != EXPECTED_PRICE_ROWS:
        raise EtlError(
            f"Final fact_prices verification failed: "
            f"actual={final_count}, "
            f"expected={EXPECTED_PRICE_ROWS}"
        )

    log.info(
        "STAGE 5 PASSED: %s price records published.",
        final_count,
    )

    return {
        "expected_rows": EXPECTED_PRICE_ROWS,
        "published_rows_this_run": published_rows,
        "published_rows_total": final_count,
        "status": "COMPLETED",
    }