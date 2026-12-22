"""
run_etl.py
Command-line entry point for Cart Operations Analytics ETL.
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime

import mysql.connector

from etl_audit import Audit
from etl_checks import EtlError

from etl_config import (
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
)

from etl_dimensions import run_dimensions
from etl_sales import run_sales
from etl_prices import run_prices


STAGES = ("preflight", "dimensions", "sales", "prices")


def setup_logging(level: str) -> str:

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)

    log_path = LOG_DIR / (
        f"etl_{datetime.now():%Y%m%d_%H%M%S}.log"
    )

    fmt = logging.Formatter(
        "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
    )

    root = logging.getLogger()
    root.setLevel(level.upper())

    logging.getLogger("mysql.connector").setLevel(
        logging.WARNING
    )

    for handler in (
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(log_path, encoding="utf-8"),
    ):
        handler.setFormatter(fmt)
        root.addHandler(handler)

    return str(log_path)


def main(argv=None) -> int:

    parser = argparse.ArgumentParser(
        description="Cart Operations Analytics ETL Pipeline"
    )

    parser.add_argument(
        "--stage",
        choices=STAGES,
        default="dimensions",
    )

    parser.add_argument(
        "--log-level",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
        default="INFO",
    )

    args = parser.parse_args(argv)

    log_path = setup_logging(args.log_level)

    log = logging.getLogger("etl.run")
    log.info("Log file: %s", log_path)

    conn = None

    try:

        settings = load_db_settings()
        conn = connect(settings)

        log.info("Connected to MySQL.")

        # PREFLIGHT
        if args.stage == "preflight":

            preflight(conn, settings.database)

            log.info("DONE (stage=preflight)")
            return 0

        # PIPELINE LOCK
        acquire_etl_lock(conn)

        log.info("Pipeline lock acquired.")

        preflight(conn, settings.database)

        audit = Audit(conn)

        # DIMENSIONS
        if args.stage == "dimensions":

            audit.mark_stale_started()

            result = run_dimensions(conn, audit)

        # SALES
        elif args.stage == "sales":

            result = run_sales(
                conn,
                audit,
                SALES_EVAL_CSV,
                TMP_DIR,
                batch_days=50,
            )

        # PRICES
        elif args.stage == "prices":

            result = run_prices(
                conn,
                audit,
                PRICES_CSV,
            )

        else:
            raise EtlError(
                f"Unsupported stage: {args.stage}"
            )

        log.info("Result: %s", result)

        log.info("Audit rows written by this run:")

        for row in audit.run_summary():

            log.info(
                "load_id=%s table=%s label=%s staged=%s "
                "published=%s status=%s secs=%s",
                *row,
            )

        log.info("DONE (stage=%s)", args.stage)

        return 0

    except EtlError as exc:

        log.error("ETL FAILED: %s", exc)
        return 1

    except mysql.connector.Error as exc:

        log.error("DATABASE ERROR: %s", exc)
        return 2

    except Exception:

        log.exception("Unexpected error")
        return 2

    finally:

        if conn is not None:

            try:
                conn.close()
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main())

