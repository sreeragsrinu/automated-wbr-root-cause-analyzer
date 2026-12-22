r"""
etl_db.py
Database access layer: connection, pre-flight + schema-contract verification,
LOAD DATA LOCAL INFILE helper.

Location : <project root>/src/data_pipeline/etl_db.py

Safety rules enforced here
  * Durability and integrity settings are NEVER changed. This module only READS
    innodb_flush_log_at_trx_commit, foreign_key_checks, unique_checks.
  * LOAD DATA LOCAL INFILE turns data errors into warnings (the server cannot abort a
    client-side file transfer), so SHOW WARNINGS is checked after every load.
  * FIELDS ESCAPED BY '' : a CSV is not backslash-escaped. MySQL's default escape
    character silently rewrites data such as  A\tB  (-> TAB) and  \N  (-> NULL).
"""
from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import List, Tuple

import mysql.connector

from etl_checks import EtlError
from etl_config import (DbSettings, ETL_LOCK_NAME, MIN_MYSQL_VERSION, SESSION_SQL_MODE)

log = logging.getLogger("etl.db")


class PreflightError(EtlError):
    pass


class LoadError(EtlError):
    pass


# --------------------------------------------------------------------------
# Connection
# --------------------------------------------------------------------------
def connect(settings: DbSettings):
    """Open a connection with client-side LOCAL INFILE enabled and the same strict
    sql_mode as the schema file. Autocommit is OFF: callers commit/rollback explicitly."""
    kwargs = {}
    if settings.use_pure:
        kwargs["use_pure"] = True       # only force pure-Python on request; by default the driver chooses
    conn = mysql.connector.connect(
        host=settings.host,
        port=settings.port,
        user=settings.user,
        password=settings.password,
        database=settings.database,
        charset="utf8mb4",
        allow_local_infile=True,
        autocommit=False,
        connection_timeout=30,
        **kwargs,
    )
    cur = conn.cursor()
    cur.execute("SET SESSION sql_mode = %s", (SESSION_SQL_MODE,))
    cur.execute("SET SESSION lc_time_names = 'en_US'")     # DAYNAME() must be English
    cur.close()
    return conn


def safe_rollback(conn) -> None:
    """Rollback that never raises (the connection may already be gone)."""
    try:
        conn.rollback()
    except Exception as exc:                              # noqa: BLE001
        log.error("Rollback failed (connection lost?): %s", exc)


def scalar(cur, sql: str, params=()):
    cur.execute(sql, tuple(params))
    row = cur.fetchone()
    return None if row is None else row[0]


def acquire_etl_lock(conn) -> None:
    """Session-level named lock: two ETL runs can never load at the same time."""
    cur = conn.cursor()
    got = scalar(cur, "SELECT GET_LOCK(%s, 0)", (ETL_LOCK_NAME,))
    cur.close()
    if got != 1:
        raise PreflightError("Another ETL run holds the pipeline lock. Wait for it to finish.")


# --------------------------------------------------------------------------
# Schema contract (generated from your schema file, see etl_schema_contract.py)
# --------------------------------------------------------------------------
def _s(v):
    """information_schema text may arrive as bytes/bytearray on some connector versions."""
    if isinstance(v, (bytes, bytearray)):
        return v.decode("utf-8")
    return v


def verify_schema_contract(conn) -> int:
    """Compare the LIVE database with the contract. Raises PreflightError listing every
    difference. Returns the number of contract items verified."""
    from etl_schema_contract import TABLES, VIEWS

    cur = conn.cursor()
    diffs: List[str] = []
    checked = 0

    cur.execute("SELECT TABLE_NAME, TABLE_TYPE, ENGINE, TABLE_COLLATION "
                "FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()")
    live_tables = {_s(r[0]): (_s(r[1]), _s(r[2]), _s(r[3])) for r in cur.fetchall()}

    for name, spec in TABLES.items():
        if name not in live_tables or live_tables[name][0] != "BASE TABLE":
            diffs.append(f"{name}: table missing")
            continue
        checked += 1
        _, engine, coll = live_tables[name]
        if engine != spec["engine"]:
            diffs.append(f"{name}: engine {engine} (expected {spec['engine']})")
        if coll != spec["collation"]:
            diffs.append(f"{name}: collation {coll} (expected {spec['collation']})")

        cur.execute("SELECT COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, COLUMN_DEFAULT, EXTRA "
                    "FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() "
                    "AND TABLE_NAME = %s ORDER BY ORDINAL_POSITION", (name,))
        live_cols = [(_s(r[0]), _s(r[1]), _s(r[2]),
                      None if r[3] is None else str(_s(r[3])), str(_s(r[4])).lower())
                     for r in cur.fetchall()]
        exp_cols = [tuple(c) for c in spec["columns"]]
        if live_cols != exp_cols:
            live_by, exp_by = {c[0]: c for c in live_cols}, {c[0]: c for c in exp_cols}
            for col in exp_by:
                if col not in live_by:
                    diffs.append(f"{name}.{col}: column missing")
                elif live_by[col] != exp_by[col]:
                    diffs.append(f"{name}.{col}: live {live_by[col][1:]} != expected {exp_by[col][1:]}")
            for col in live_by:
                if col not in exp_by:
                    diffs.append(f"{name}.{col}: unexpected extra column")
            if [c[0] for c in live_cols] != [c[0] for c in exp_cols] and not diffs:
                diffs.append(f"{name}: column order differs")
        checked += len(exp_cols)

        cur.execute("SELECT INDEX_NAME, NON_UNIQUE, SEQ_IN_INDEX, COLUMN_NAME "
                    "FROM information_schema.STATISTICS WHERE TABLE_SCHEMA = DATABASE() "
                    "AND TABLE_NAME = %s ORDER BY INDEX_NAME, SEQ_IN_INDEX", (name,))
        live_idx: dict = {}
        for r in cur.fetchall():
            e = live_idx.setdefault(_s(r[0]), {"unique": int(r[1]) == 0, "columns": []})
            e["columns"].append(_s(r[3]))
        if live_idx != spec["indexes"]:
            diffs.append(f"{name}: indexes differ (live={live_idx}, expected={spec['indexes']})")
        checked += len(spec["indexes"])

        cur.execute(
            "SELECT k.CONSTRAINT_NAME, k.COLUMN_NAME, k.REFERENCED_TABLE_NAME, "
            "k.REFERENCED_COLUMN_NAME, r.UPDATE_RULE, r.DELETE_RULE "
            "FROM information_schema.KEY_COLUMN_USAGE k "
            "JOIN information_schema.REFERENTIAL_CONSTRAINTS r "
            "  ON r.CONSTRAINT_SCHEMA = k.TABLE_SCHEMA AND r.CONSTRAINT_NAME = k.CONSTRAINT_NAME "
            "WHERE k.TABLE_SCHEMA = DATABASE() AND k.TABLE_NAME = %s "
            "AND k.REFERENCED_TABLE_NAME IS NOT NULL ORDER BY k.CONSTRAINT_NAME, k.ORDINAL_POSITION",
            (name,))
        live_fk = {_s(r[0]): tuple(_s(x) for x in r[1:]) for r in cur.fetchall()}
        exp_fk = {k: tuple(v) for k, v in spec["foreign_keys"].items()}
        if live_fk != exp_fk:
            diffs.append(f"{name}: foreign keys differ (live={live_fk}, expected={exp_fk})")
        checked += len(exp_fk)

        cur.execute("SELECT CONSTRAINT_NAME FROM information_schema.TABLE_CONSTRAINTS "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s "
                    "AND CONSTRAINT_TYPE = 'CHECK' ORDER BY CONSTRAINT_NAME", (name,))
        live_ck = [_s(r[0]) for r in cur.fetchall()]
        if live_ck != spec["checks"]:
            diffs.append(f"{name}: CHECK constraints differ (live={live_ck}, expected={spec['checks']})")
        checked += len(spec["checks"])

    for v in VIEWS:
        if v not in live_tables or live_tables[v][0] != "VIEW":
            diffs.append(f"view {v}: missing")
        checked += 1
    cur.close()

    if diffs:
        shown = "\n  - ".join(diffs[:25])
        raise PreflightError(
            f"The live database does NOT match cart_database_schema.sql "
            f"({len(diffs)} difference(s)):\n  - {shown}\n"
            f"Fix the database (or regenerate etl_schema_contract.py if the change is intentional) "
            f"before loading.")
    return checked


# --------------------------------------------------------------------------
# Pre-flight (read-only: writes nothing, takes no lock)
# --------------------------------------------------------------------------
def preflight(conn, expected_database: str) -> dict:
    cur = conn.cursor()
    info: dict = {}

    version = scalar(cur, "SELECT VERSION()")
    m = re.match(r"(\d+)\.(\d+)\.(\d+)", version or "")
    if not m:
        raise PreflightError(f"Cannot parse MySQL version: {version!r}")
    info["mysql_version"] = version
    if tuple(int(x) for x in m.groups()) < MIN_MYSQL_VERSION:
        raise PreflightError(f"MySQL {version} is older than the minimum "
                             f"{'.'.join(map(str, MIN_MYSQL_VERSION))} required by the schema.")

    db = scalar(cur, "SELECT DATABASE()")
    if db != expected_database:
        raise PreflightError(f"Connected to database {db!r}, expected {expected_database!r}.")
    info["database"] = db

    info["schema_items_verified"] = verify_schema_contract(conn)

    if scalar(cur, "SELECT @@GLOBAL.local_infile") != 1:
        raise PreflightError(
            "The server has local_infile = OFF. A MySQL administrator must run:\n"
            "    SET GLOBAL local_infile = 1;\n"
            "(You may set it back to 0 after the load. The pipeline does not change it.)")

    if scalar(cur, "SELECT @@SESSION.sql_require_primary_key") == 1:
        raise PreflightError(
            "sql_require_primary_key is ON, but the stg_* tables have no primary key "
            "(see PART 3 of the schema). Turn it off for this user/session or add a surrogate key.")

    flush = scalar(cur, "SELECT @@GLOBAL.innodb_flush_log_at_trx_commit")
    info["innodb_flush_log_at_trx_commit"] = flush
    if flush != 1:
        log.warning("innodb_flush_log_at_trx_commit = %s (full durability is 1). The pipeline "
                    "will NOT change it, but a crash could lose recent commits.", flush)
    fk = scalar(cur, "SELECT @@SESSION.foreign_key_checks")
    uq = scalar(cur, "SELECT @@SESSION.unique_checks")
    if fk != 1 or uq != 1:
        raise PreflightError(f"Session foreign_key_checks={fk}, unique_checks={uq}; both must be 1.")
    info["foreign_key_checks"], info["unique_checks"] = fk, uq

    cur.close()
    conn.rollback()                      # end the read snapshot; nothing was written
    log.info("Pre-flight OK: %s", info)
    return info


# --------------------------------------------------------------------------
# LOAD DATA LOCAL INFILE
# --------------------------------------------------------------------------
def detect_line_terminator(path: Path) -> str:
    """SQL-escaped line terminator of a CSV. Fails on mixed or missing terminators
    (inspects the first 4 MB)."""
    with open(path, "rb") as fh:
        head = fh.read(4 * 1024 * 1024)
    crlf = head.count(b"\r\n")
    lf = head.count(b"\n") - crlf
    if crlf and lf:
        raise LoadError(f"{path.name}: mixed line endings ({crlf} CRLF and {lf} LF-only lines). "
                        f"Re-save the file with one consistent line ending.")
    if crlf:
        return "\\r\\n"
    if lf:
        return "\\n"
    raise LoadError(f"{path.name}: no line terminator found in the first 4 MB.")


def load_local_infile(conn, table: str, path: Path, column_list_sql: str,
                      set_sql: str = "", ignore_lines: int = 1) -> int:
    """
    LOAD DATA LOCAL INFILE, failing on ANY warning. Returns the row count the server
    reports. `table`, `column_list_sql`, `set_sql` are code constants, never user input;
    the file path is passed as a bound parameter.
    """
    posix_path = path.resolve().as_posix()
    bad = [ch for ch in ("'", '"', "\\") if ch in posix_path]
    if bad:
        # mysql-connector-python escapes these characters in the statement and then fails to
        # find the file (verified by test), so refuse instead of failing obscurely.
        raise LoadError(f"File path contains an unsupported character {bad}: {posix_path}\n"
                        f"Use a path without quotes or backslashes (for temporary files set "
                        f"ETL_TMP_DIR to such a folder).")
    term = detect_line_terminator(path)
    sql = (
        "LOAD DATA LOCAL INFILE %s\n"
        f"INTO TABLE {table}\n"
        "CHARACTER SET utf8mb4\n"
        "FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '\"' ESCAPED BY ''\n"
        f"LINES TERMINATED BY '{term}'\n"
        f"IGNORE {int(ignore_lines)} LINES\n"
        f"{column_list_sql}\n{set_sql}"
    )
    cur = conn.cursor()
    try:
        cur.execute(sql, (posix_path,))
        loaded = cur.rowcount
        cur.execute("SHOW WARNINGS")
        warnings: List[Tuple] = [w for w in cur.fetchall() if _s(w[0]) in ("Warning", "Error")]
    finally:
        cur.close()
    # Staging is not business data: commit so loaded rows stay visible for inspection
    # even if a later check fails.
    conn.commit()
    if warnings:
        sample = "; ".join(f"[{w[1]}] {_s(w[2])}" for w in warnings[:5])
        raise LoadError(
            f"LOAD DATA into {table} from {path.name} raised {len(warnings)} warning(s) "
            f"(rows may have been altered or skipped). First: {sample}. "
            f"The staged data was left in place for inspection; nothing was published.")
    return int(loaded)
