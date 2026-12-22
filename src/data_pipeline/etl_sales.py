"""
etl_sales.py
Stage 4: wide-to-long sales ETL for Cart Operations Analytics.

Reads sales_train_evaluation.csv in bounded day batches and publishes to fact_sales.
Uses the existing Audit and LOAD DATA LOCAL INFILE helpers.

Safety:
- Never truncates non-empty staging data at startup.
- Creates a STARTED audit record before each staging load.
- Records load/validation failures as FAILED while retaining staging for inspection.
- Checks the exact row count for every day, not only the batch total.
- Verifies already-completed batches against fact_sales before skipping them.
- Refuses to reload a date range that has fact rows but no COMPLETED audit record.
- Publishes fact rows and the COMPLETED audit marker in one transaction.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Dict, List, Tuple

import pandas as pd

from etl_audit import Audit
from etl_checks import CheckList, EtlError, ValidationError
from etl_db import LoadError, load_local_infile, safe_rollback

log = logging.getLogger("etl.sales")

TARGET = "fact_sales"
EXPECTED_SERIES = 30_490
EXPECTED_DAYS = 1_941
EXPECTED_ROWS = EXPECTED_SERIES * EXPECTED_DAYS
ALL_ID_COLUMNS = ["id", "item_id", "dept_id", "cat_id", "store_id", "state_id"]


def _scalar(conn, sql: str, params: tuple = ()):
    cur = conn.cursor()
    try:
        cur.execute(sql, params)
        row = cur.fetchone()
        return None if row is None else row[0]
    finally:
        cur.close()


def _rows(conn, sql: str, params: tuple = ()) -> List[tuple]:
    cur = conn.cursor()
    try:
        cur.execute(sql, params)
        return cur.fetchall()
    finally:
        cur.close()


def _batch_ranges(first_day: int, last_day: int, batch_days: int):
    if not 1 <= batch_days <= 100:
        raise ValueError("batch_days must be between 1 and 100.")
    start = first_day
    while start <= last_day:
        end = min(start + batch_days - 1, last_day)
        yield start, end
        start = end + 1


def _check_source_header(source: Path) -> None:
    if not source.is_file():
        raise FileNotFoundError(f"Sales source file not found: {source}")

    header = pd.read_csv(source, nrows=0).columns.tolist()
    expected = ALL_ID_COLUMNS + [f"d_{n}" for n in range(1, EXPECTED_DAYS + 1)]

    if header != expected:
        raise ValidationError(
            "Sales evaluation CSV header does not match the expected six ID "
            "columns followed by d_1 through d_1941 in order."
        )


def _read_batch(source: Path, first_day: int, last_day: int) -> pd.DataFrame:
    day_cols = [f"d_{n}" for n in range(first_day, last_day + 1)]
    usecols = ["item_id", "store_id", *day_cols]

    frame = pd.read_csv(
        source,
        usecols=usecols,
        dtype={
            "item_id": "string",
            "store_id": "string",
            **{col: "int32" for col in day_cols},
        },
        low_memory=False,
    )

    if len(frame) != EXPECTED_SERIES:
        raise ValidationError(
            f"Source has {len(frame):,} series; expected {EXPECTED_SERIES:,}."
        )
    if frame[["item_id", "store_id"]].isna().any().any():
        raise ValidationError("Source contains blank item_id/store_id values.")
    if frame.duplicated(["item_id", "store_id"]).any():
        raise ValidationError("Source contains duplicate item_id/store_id series.")

    values = frame[day_cols]
    if (values < 0).any().any():
        raise ValidationError("Source contains negative units_sold values.")
    if (values > 65535).any().any():
        raise ValidationError(
            "Source contains units_sold above the fact_sales SMALLINT UNSIGNED limit."
        )
    if not all(str(values[col].dtype) == "int32" for col in day_cols):
        raise ValidationError("Sales day columns were not parsed as int32.")

    return frame


def _write_batch_csv(
    frame: pd.DataFrame,
    first_day: int,
    last_day: int,
    output_path: Path,
) -> Tuple[int, Dict[int, int]]:
    day_cols = [f"d_{n}" for n in range(first_day, last_day + 1)]
    source_totals = {
        int(col[2:]): int(frame[col].sum())
        for col in day_cols
    }

    long_df = frame.melt(
        id_vars=["store_id", "item_id"],
        value_vars=day_cols,
        var_name="day",
        value_name="units_sold",
    )
    long_df["d_num"] = long_df["day"].str.slice(2).astype("int16")
    long_df.drop(columns=["day"], inplace=True)
    long_df = long_df[["d_num", "store_id", "item_id", "units_sold"]]

    expected_rows = EXPECTED_SERIES * len(day_cols)
    if len(long_df) != expected_rows:
        raise ValidationError(
            f"Prepared batch has {len(long_df):,} rows; expected {expected_rows:,}."
        )
    if long_df.isna().any().any():
        raise ValidationError("Prepared sales batch contains null values.")
    if (long_df["units_sold"] < 0).any():
        raise ValidationError("Prepared sales batch contains negative units.")

    long_df.to_csv(
        output_path,
        index=False,
        header=False,
        encoding="utf-8",
        lineterminator="\n",
    )
    return expected_rows, source_totals


def _validate_staging(
    conn,
    first_day: int,
    last_day: int,
    expected_rows: int,
    source_totals: Dict[int, int],
) -> None:
    checks = CheckList(f"sales staging d_{first_day}-d_{last_day}")

    actual_rows = int(_scalar(conn, "SELECT COUNT(*) FROM stg_sales_long") or 0)
    checks.expect_equal("total staging rows", actual_rows, expected_rows)

    duplicate_groups = int(
        _scalar(
            conn,
            "SELECT COUNT(*) FROM ("
            " SELECT d_num, store_id, item_id "
            " FROM stg_sales_long "
            " GROUP BY d_num, store_id, item_id "
            " HAVING COUNT(*) > 1"
            ") AS duplicate_keys",
        )
        or 0
    )
    checks.expect_zero("duplicate staging keys", duplicate_groups)

    invalid_rows = int(
        _scalar(
            conn,
            "SELECT COUNT(*) FROM stg_sales_long "
            "WHERE d_num < %s OR d_num > %s "
            "OR units_sold < 0 OR units_sold > 65535",
            (first_day, last_day),
        )
        or 0
    )
    checks.expect_zero("invalid day or units range", invalid_rows)

    unmapped_rows = int(
        _scalar(
            conn,
            "SELECT COUNT(*) "
            "FROM stg_sales_long s "
            "LEFT JOIN dim_date d ON d.date_key = s.d_num "
            "LEFT JOIN dim_store st ON st.store_id = s.store_id "
            "LEFT JOIN dim_product p ON p.item_id = s.item_id "
            "WHERE d.date_key IS NULL "
            "OR st.store_key IS NULL "
            "OR p.product_key IS NULL",
        )
        or 0
    )
    checks.expect_zero("unmapped date/store/product rows", unmapped_rows)

    daily_rows = _rows(
        conn,
        "SELECT d_num, COUNT(*), SUM(units_sold) "
        "FROM stg_sales_long "
        "GROUP BY d_num ORDER BY d_num",
    )
    actual_by_day = {
        int(day): (int(row_count), int(units_total))
        for day, row_count, units_total in daily_rows
    }

    expected_days = set(range(first_day, last_day + 1))
    checks.expect_equal(
        "daily key coverage",
        sorted(actual_by_day),
        sorted(expected_days),
    )

    for day in range(first_day, last_day + 1):
        actual = actual_by_day.get(day)
        checks.expect_equal(
            f"row count d_{day}",
            None if actual is None else actual[0],
            EXPECTED_SERIES,
        )
        checks.expect_equal(
            f"units total d_{day}",
            None if actual is None else actual[1],
            source_totals[day],
        )

    checks.raise_if_failed()


def _verify_published_batch(
    conn,
    first_day: int,
    last_day: int,
    source_totals: Dict[int, int],
) -> None:
    """Verify a previously COMPLETED batch before allowing the runner to skip it."""
    rows = _rows(
        conn,
        "SELECT date_key, COUNT(*), SUM(units_sold) "
        "FROM fact_sales "
        "WHERE date_key BETWEEN %s AND %s "
        "GROUP BY date_key ORDER BY date_key",
        (first_day, last_day),
    )
    actual = {
        int(day): (int(row_count), int(units_total))
        for day, row_count, units_total in rows
    }

    for day in range(first_day, last_day + 1):
        values = actual.get(day)
        if values is None:
            raise ValidationError(
                f"Audit says d_{day} is COMPLETED, but fact_sales has no rows for it."
            )
        if values[0] != EXPECTED_SERIES:
            raise ValidationError(
                f"Completed d_{day} has {values[0]:,} fact rows; "
                f"expected {EXPECTED_SERIES:,}."
            )
        if values[1] != source_totals[day]:
            raise ValidationError(
                f"Completed d_{day} units total {values[1]:,} does not match "
                f"source total {source_totals[day]:,}."
            )

    if len(actual) != last_day - first_day + 1:
        raise ValidationError("Completed batch has an unexpected fact date range.")


def _publish_batch(
    conn,
    audit: Audit,
    load_id: int,
    expected_rows: int,
) -> int:
    cur = conn.cursor()
    try:
        cur.execute(
            "INSERT INTO fact_sales "
            "(date_key, store_key, product_key, units_sold) "
            "SELECT s.d_num, st.store_key, p.product_key, s.units_sold "
            "FROM stg_sales_long s "
            "JOIN dim_store st ON st.store_id = s.store_id "
            "JOIN dim_product p ON p.item_id = s.item_id "
            "JOIN dim_date d ON d.date_key = s.d_num "
            "ORDER BY s.d_num, st.store_key, p.product_key"
        )
        inserted = int(cur.rowcount)

        if inserted != expected_rows:
            raise ValidationError(
                f"INSERT published {inserted:,} rows; expected {expected_rows:,}."
            )

        # Fact rows and COMPLETED audit status commit atomically.
        audit.complete(load_id, inserted)
        conn.commit()
        return inserted
    except Exception:
        safe_rollback(conn)
        raise
    finally:
        cur.close()


def _truncate_stage(conn) -> None:
    cur = conn.cursor()
    try:
        cur.execute("TRUNCATE TABLE stg_sales_long")
        conn.commit()
    finally:
        cur.close()


def run_sales(
    conn,
    audit: Audit,
    source_csv: Path,
    tmp_dir: Path,
    batch_days: int = 50,
) -> Dict[str, int]:
    source_csv = Path(source_csv)
    tmp_dir = Path(tmp_dir)

    if not 1 <= batch_days <= 100:
        raise ValueError("batch_days must be between 1 and 100.")

    tmp_dir.mkdir(parents=True, exist_ok=True)
    _check_source_header(source_csv)

    expected_dimensions = {
        "dim_date": 1969,
        "dim_store": 10,
        "dim_product": 3049,
    }
    for table, expected in expected_dimensions.items():
        actual = int(_scalar(conn, f"SELECT COUNT(*) FROM {table}") or 0)
        if actual != expected:
            raise ValidationError(
                f"{table} has {actual:,} rows; expected {expected:,}. "
                "Complete and verify the dimensions stage first."
            )

    staged_before = int(_scalar(conn, "SELECT COUNT(*) FROM stg_sales_long") or 0)
    if staged_before:
        raise EtlError(
            f"stg_sales_long contains {staged_before:,} leftover rows. "
            "Nothing was changed. Inspect the failed batch and its audit record "
            "before deciding whether staging can be cleared."
        )

    # Called only while the runner holds the pipeline lock.
    audit.mark_stale_started()

    summary = {
        "expected_rows": EXPECTED_ROWS,
        "published_rows_this_run": 0,
        "completed_batches": 0,
        "skipped_batches": 0,
    }
    batches = list(_batch_ranges(1, EXPECTED_DAYS, batch_days))
    log.info(
        "Stage 4 starting: %s days, %s batches, %s expected fact rows.",
        EXPECTED_DAYS,
        len(batches),
        EXPECTED_ROWS,
    )

    for batch_no, (first_day, last_day) in enumerate(batches, start=1):
        label = f"d_{first_day}-d_{last_day}"
        log.info("[%s/%s] Preparing %s.", batch_no, len(batches), label)

        frame = _read_batch(source_csv, first_day, last_day)
        csv_path = tmp_dir / f"sales_{first_day:04d}_{last_day:04d}.csv"
        expected_rows, source_totals = _write_batch_csv(
            frame, first_day, last_day, csv_path
        )
        del frame

        if audit.is_completed(TARGET, label):
            _verify_published_batch(
                conn, first_day, last_day, source_totals
            )
            summary["skipped_batches"] += 1
            csv_path.unlink(missing_ok=True)
            log.info("[%s/%s] VERIFIED and skipped %s.", batch_no, len(batches), label)
            continue

        existing_fact_rows = int(
            _scalar(
                conn,
                "SELECT COUNT(*) FROM fact_sales "
                "WHERE date_key BETWEEN %s AND %s",
                (first_day, last_day),
            )
            or 0
        )
        if existing_fact_rows:
            raise EtlError(
                f"{label} has {existing_fact_rows:,} fact_sales rows but no "
                "COMPLETED audit record. Refusing to risk duplicate publication."
            )

        load_id = None
        published = False

        try:
            # STARTED is committed before LOAD DATA so every attempted batch is auditable.
            load_id = audit.start(
                TARGET,
                label,
                first_date_key=first_day,
                last_date_key=last_day,
                rows_staged=expected_rows,
            )

            loaded = load_local_infile(
                conn,
                "stg_sales_long",
                csv_path,
                "(d_num, store_id, item_id, units_sold)",
                ignore_lines=0,
            )
            if loaded != expected_rows:
                raise LoadError(
                    f"{label}: LOAD DATA reported {loaded:,} rows; "
                    f"expected {expected_rows:,}."
                )

            _validate_staging(
                conn, first_day, last_day, expected_rows, source_totals
            )

            inserted = _publish_batch(conn, audit, load_id, expected_rows)
            published = True

            summary["published_rows_this_run"] += inserted
            summary["completed_batches"] += 1

            log.info(
                "[%s/%s] PUBLISHED %s: %s rows.",
                batch_no, len(batches), label, inserted,
            )

        except Exception as exc:
            safe_rollback(conn)

            # Do not overwrite COMPLETED if a commit succeeded but the client
            # encountered an error while receiving the commit acknowledgement.
            if load_id is not None and not published:
                try:
                    if not audit.is_completed(TARGET, label):
                        audit.fail(load_id, str(exc))
                except Exception:
                    log.exception("Could not verify/update audit status for %s.", label)

            log.exception(
                "Batch %s failed. Staging data, if loaded, has been retained. "
                "Temporary CSV: %s",
                label,
                csv_path,
            )
            raise

        # Cleanup occurs only after the fact rows and COMPLETED audit marker commit.
        try:
            _truncate_stage(conn)
        except Exception as exc:
            raise EtlError(
                f"{label} was published successfully, but staging cleanup failed. "
                "The audit remains COMPLETED. Do not rerun until stg_sales_long "
                f"has been inspected. Cleanup error: {exc}"
            ) from exc

        csv_path.unlink(missing_ok=True)

    final_count = int(_scalar(conn, "SELECT COUNT(*) FROM fact_sales") or 0)
    if final_count != EXPECTED_ROWS:
        raise ValidationError(
            f"fact_sales contains {final_count:,} rows; expected {EXPECTED_ROWS:,}. "
            "Review the batch audit records before attempting a restart."
        )

    final_daily = _rows(
        conn,
        "SELECT date_key, COUNT(*) "
        "FROM fact_sales "
        "WHERE date_key BETWEEN 1 AND %s "
        "GROUP BY date_key ORDER BY date_key",
        (EXPECTED_DAYS,),
    )
    daily_counts = {int(day): int(count) for day, count in final_daily}
    if set(daily_counts) != set(range(1, EXPECTED_DAYS + 1)):
        raise ValidationError(
            "Final fact_sales validation found missing or unexpected date keys."
        )
    wrong_days = {
        day: count
        for day, count in daily_counts.items()
        if count != EXPECTED_SERIES
    }
    if wrong_days:
        sample = list(wrong_days.items())[:10]
        raise ValidationError(
            f"Final fact_sales daily row-count validation failed: {sample}"
        )

    summary["published_rows_total"] = final_count
    log.info(
        "Stage 4 PASSED: %s fact rows; all %s days contain exactly %s series.",
        final_count,
        EXPECTED_DAYS,
        EXPECTED_SERIES,
    )
    return summary
