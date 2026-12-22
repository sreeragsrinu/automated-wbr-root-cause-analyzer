"""
etl_config.py
Central configuration for the Cart ETL pipeline.

Location : <project root>/src/data_pipeline/etl_config.py
Rules    : No secrets live in this file. The database password comes from the
           MYSQL_PASSWORD environment variable (or a .env file), or is asked
           for interactively with getpass.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from getpass import getpass
from pathlib import Path

from etl_checks import EtlError

# --------------------------------------------------------------------------
# Paths (this file is <root>/src/data_pipeline/etl_config.py -> parents[2])
# --------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _load_dotenv() -> None:
    """Load <project root>/.env if python-dotenv is installed (optional)."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(PROJECT_ROOT / ".env", override=False)


_load_dotenv()

RAW_DIR = PROJECT_ROOT / "data" / "raw"
# Temporary CSV chunks (60-120 MB each in the sales stage). If the project lives in
# OneDrive, set ETL_TMP_DIR (e.g. C:/etl_tmp) so sync does not touch these files.
TMP_DIR = Path(os.environ.get("ETL_TMP_DIR", PROJECT_ROOT / "data" / "processed" / "etl_tmp"))
LOG_DIR = PROJECT_ROOT / "logs"
REPORT_DIR = PROJECT_ROOT / "reports"

CALENDAR_CSV = RAW_DIR / "calendar.csv"
SALES_EVAL_CSV = RAW_DIR / "sales_train_evaluation.csv"
SALES_VALID_CSV = RAW_DIR / "sales_train_validation.csv"
PRICES_CSV = RAW_DIR / "sell_prices.csv"

# --------------------------------------------------------------------------
# Expected values (from the schema header and the project brief)
# --------------------------------------------------------------------------
EXPECTED_ROWS = {
    "dim_week": 282,
    "dim_date": 1969,
    "dim_store": 10,
    "dim_product": 3049,
    "stg_item_store": 30490,
    "fact_sales": 59_181_090,
    "fact_prices": 6_841_121,
}
# Facts about the M5 calendar (confirmed against the d_1 / wday rows of your calendar.csv
# and the schema header: d_1941 = 2016-05-22, wm_yr_wk 11101 .. 11621).
EXPECTED_FIRST_DATE = "2011-01-29"     # d_1  (a Saturday, wday = 1)
EXPECTED_D1941_DATE = "2016-05-22"     # last day of sales_train_evaluation.csv
EXPECTED_LAST_DATE = "2016-06-19"      # d_1969
EXPECTED_MIN_WEEK = 11101
EXPECTED_MAX_WEEK = 11621
WEEKDAY_BY_WDAY = ["Saturday", "Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]

EXPECTED_EVAL_DAYS = 1941        # d_1 .. d_1941 in sales_train_evaluation.csv
EXPECTED_VALID_DAYS = 1913       # d_1 .. d_1913 in sales_train_validation.csv
EXPECTED_SERIES = 30490          # item-store combinations

SALES_ID_COLUMNS = ["id", "item_id", "dept_id", "cat_id", "store_id", "state_id"]

# Same strict session mode the schema file uses (PART 0). Session scope only.
SESSION_SQL_MODE = (
    "ONLY_FULL_GROUP_BY,STRICT_ALL_TABLES,NO_ZERO_IN_DATE,NO_ZERO_DATE,"
    "ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION"
)

MIN_MYSQL_VERSION = (8, 0, 22)   # schema header: views need 8.0.22+
ETL_LOCK_NAME = "cart_etl_pipeline"


class ConfigError(EtlError):
    """Missing or invalid configuration."""


# --------------------------------------------------------------------------
# Database settings
# --------------------------------------------------------------------------
@dataclass
class DbSettings:
    host: str
    port: int
    user: str
    database: str
    password: str = field(repr=False)   # never printed in logs or tracebacks
    use_pure: bool = False              # MYSQL_USE_PURE=1 forces the pure-Python driver


def load_db_settings() -> DbSettings:
    """Read connection settings from the environment (.env supported)."""
    password = os.environ.get("MYSQL_PASSWORD")
    if password is None:
        if not sys.stdin.isatty():
            raise ConfigError(
                "MYSQL_PASSWORD is not set and there is no terminal to prompt on. "
                "Set MYSQL_PASSWORD in the environment or in <project root>/.env."
            )
        user = os.environ.get("MYSQL_USER", "root")
        password = getpass(f"MySQL password for user '{user}': ")
    try:
        port = int(os.environ.get("MYSQL_PORT", "3306"))
    except ValueError:
        raise ConfigError("MYSQL_PORT must be an integer.")
    return DbSettings(
        host=os.environ.get("MYSQL_HOST", "127.0.0.1"),
        port=port,
        user=os.environ.get("MYSQL_USER", "root"),
        database=os.environ.get("MYSQL_DATABASE", "cart_operations_analytics"),
        password=password,
        use_pure=os.environ.get("MYSQL_USE_PURE", "0") == "1",
    )
