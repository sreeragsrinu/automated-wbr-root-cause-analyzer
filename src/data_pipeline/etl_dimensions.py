"""
etl_dimensions.py  (STAGE 1, revision 2 - audited)
Loads dim_week, dim_date, dim_store and dim_product.

Location : <project root>/src/data_pipeline/etl_dimensions.py

Flow
  1. Check the sales CSV header (6 id columns + d_1..d_1941, nothing else).
  2. calendar.csv -> stg_calendar (LOAD DATA LOCAL INFILE) -> staging checks and
     independent source control totals -> dim_week -> dim_date
  3. sales eval CSV (first 6 columns) -> stg_item_store -> staging checks and control
     totals -> dim_store -> dim_product
  4. Post-load validation (counts, keys, orphans, drift against staging).
  5. Truncate the two staging tables (only after validation, schema PART 3).

Re-run safety
  * INSERTs use NOT EXISTS, so existing rows are never duplicated or overwritten; a drift
    check fails loudly if an existing row differs from the source.
  * dim_store.store_key and dim_product.product_key are assigned EXPLICITLY
    (current MAX + ROW_NUMBER over the natural key). Relying on AUTO_INCREMENT was a defect:
    a failed INSERT ... SELECT burns AUTO_INCREMENT values, so a retry produced keys that
    start at e.g. 256 and fail the 1..N check forever.
"""
from __future__ import annotations

import csv
import logging
from decimal import Decimal
from pathlib import Path
from typing import Dict, List, Tuple

import pandas as pd

from etl_audit import Audit
from etl_checks import CheckList
from etl_config import (CALENDAR_CSV, EXPECTED_D1941_DATE, EXPECTED_EVAL_DAYS,
                        EXPECTED_FIRST_DATE, EXPECTED_LAST_DATE, EXPECTED_MAX_WEEK,
                        EXPECTED_MIN_WEEK, EXPECTED_ROWS, SALES_EVAL_CSV,
                        SALES_ID_COLUMNS, TMP_DIR, WEEKDAY_BY_WDAY)
from etl_db import LoadError, load_local_infile, safe_rollback, scalar

log = logging.getLogger("etl.dimensions")

EXPECTED_DEPARTMENTS = 7
EXPECTED_CATEGORIES = 3
EXPECTED_STATES = 3


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _one(conn, sql: str) -> Tuple:
    """First row of a query as a tuple (Decimal sums -> int)."""
    cur = conn.cursor()
    cur.execute(sql)
    row = cur.fetchone()
    cur.close()
    return tuple(int(v) if isinstance(v, Decimal) else v for v in row)


def _count_csv_rows(path: Path) -> int:
    """Data rows in a CSV (header excluded), counted with the csv module."""
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.reader(fh)
        next(reader)
        return sum(1 for _ in reader)


def _count_data_lines(path: Path) -> int:
    """Independent raw line count (header excluded) - used to prove that a parser such
    as pandas did not skip any line."""
    newlines, last = 0, b""
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(8 * 1024 * 1024)
            if not chunk:
                break
            newlines += chunk.count(b"\n")
            last = chunk[-1:]
    lines = newlines + (0 if last == b"\n" or last == b"" else 1)
    return lines - 1


def _publish(conn, audit: Audit, target: str, label: str, rows_staged: int, sql: str) -> int:
    """One audited, atomic INSERT ... SELECT (the COMPLETED audit row commits with the data)."""
    load_id = audit.start(target, label, rows_staged=rows_staged)
    cur = conn.cursor()
    try:
        cur.execute(sql)
        published = cur.rowcount
        audit.complete(load_id, published, "0 new rows (already loaded)" if published == 0 else None)
        conn.commit()
        log.info("%s: %d new row(s) published (staged %d)", target, published, rows_staged)
        return published
    except Exception as exc:
        safe_rollback(conn)
        audit.fail(load_id, f"{type(exc).__name__}: {exc}")
        raise
    finally:
        try:
            cur.close()
        except Exception:                                  # noqa: BLE001
            pass


def _compare_totals(ck: CheckList, label: str, src: Dict, db: Dict) -> None:
    for key, src_val in src.items():
        ck.add(f"{label} control total '{key}' source == staging",
               src_val == db[key], f"source={src_val}, staging={db[key]}")


# --------------------------------------------------------------------------
# 1. Source header check
# --------------------------------------------------------------------------
def check_sales_header(path: Path = SALES_EVAL_CSV) -> int:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        header = next(csv.reader(fh))
    ck = CheckList("sales_header")
    ck.expect_equal("first 6 columns", header[:6], SALES_ID_COLUMNS)
    day_cols = header[6:]
    ck.add("day columns are d_1..d_N with no gaps or extras",
           day_cols == [f"d_{i}" for i in range(1, len(day_cols) + 1)], f"count={len(day_cols)}")
    ck.expect_equal("number of day columns", len(day_cols), EXPECTED_EVAL_DAYS)
    ck.raise_if_failed()
    return len(day_cols)


# --------------------------------------------------------------------------
# 2a. Calendar -> stg_calendar
# --------------------------------------------------------------------------
CALENDAR_COLUMNS_SQL = (
    "(@date, @wm_yr_wk, @weekday, @wday, @month, @year, @d,\n"
    " @event_name_1, @event_type_1, @event_name_2, @event_type_2,\n"
    " @snap_CA, @snap_TX, @snap_WI)"
)
CALENDAR_SET_SQL = (
    "SET calendar_date = @date, wm_yr_wk = @wm_yr_wk, weekday = @weekday,\n"
    "    wday = @wday, `month` = @month, `year` = @year, d = @d,\n"
    "    event_name_1 = NULLIF(@event_name_1, ''),\n"
    "    event_type_1 = NULLIF(@event_type_1, ''),\n"
    "    event_name_2 = NULLIF(@event_name_2, ''),\n"
    "    event_type_2 = NULLIF(@event_type_2, ''),\n"
    "    snap_CA = @snap_CA, snap_TX = @snap_TX, snap_WI = @snap_WI"
)

_CAL_INT_COLS = ["wm_yr_wk", "wday", "month", "year", "snap_CA", "snap_TX", "snap_WI"]
_CAL_TXT_COLS = ["event_name_1", "event_type_1", "event_name_2", "event_type_2"]


def calendar_source_totals(path: Path = CALENDAR_CSV) -> Dict:
    """Control totals computed from the CSV itself, independent of MySQL."""
    t: Dict = {"rows": 0, "sum_weekday_chars": 0, "sum_d_chars": 0}
    for c in _CAL_INT_COLS:
        t[f"sum_{c}"] = 0
    for c in _CAL_TXT_COLS:
        t[f"{c}_nonempty"] = 0
        t[f"{c}_chars"] = 0
    min_date = max_date = None
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for n, row in enumerate(csv.DictReader(fh), start=2):     # n = file line number
            t["rows"] += 1
            for c in _CAL_INT_COLS:
                try:
                    t[f"sum_{c}"] += int(row[c])
                except (ValueError, TypeError):
                    raise LoadError(f"{path.name} line {n}: column {c} is not an integer: {row[c]!r}")
            for c in _CAL_TXT_COLS:
                v = row[c] or ""
                t[f"{c}_nonempty"] += 1 if v != "" else 0
                t[f"{c}_chars"] += len(v)
            t["sum_weekday_chars"] += len(row["weekday"])
            t["sum_d_chars"] += len(row["d"])
            dt_ = row["date"]
            min_date = dt_ if min_date is None or dt_ < min_date else min_date
            max_date = dt_ if max_date is None or dt_ > max_date else max_date
    t["min_date"], t["max_date"] = min_date, max_date
    return t


def _calendar_db_totals(conn) -> Dict:
    exprs: List[Tuple[str, str]] = [("rows", "COUNT(*)"),
                                    ("sum_weekday_chars", "SUM(CHAR_LENGTH(weekday))"),
                                    ("sum_d_chars", "SUM(CHAR_LENGTH(d))")]
    for c in _CAL_INT_COLS:
        col = f"`{c}`" if c in ("month", "year") else c
        exprs.append((f"sum_{c}", f"SUM({col})"))
    for c in _CAL_TXT_COLS:
        exprs.append((f"{c}_nonempty", f"COUNT({c})"))
        exprs.append((f"{c}_chars", f"COALESCE(SUM(CHAR_LENGTH({c})), 0)"))
    exprs += [("min_date", "MIN(calendar_date)"), ("max_date", "MAX(calendar_date)")]
    row = _one(conn, "SELECT " + ", ".join(e for _, e in exprs) + " FROM stg_calendar")
    out = {name: val for (name, _), val in zip(exprs, row)}
    out["min_date"] = out["min_date"].isoformat() if out["min_date"] else None
    out["max_date"] = out["max_date"].isoformat() if out["max_date"] else None
    return out


def check_stg_calendar(conn, source_totals: Dict) -> CheckList:
    """Schema PART 8.1 + NULL, domain, M5-structure checks + source control totals."""
    ck = CheckList("stg_calendar")
    n, d_dist, date_dist = _one(conn,
        "SELECT COUNT(*), COUNT(DISTINCT d), COUNT(DISTINCT calendar_date) FROM stg_calendar")
    ck.expect_equal("staged rows == source CSV rows", n, source_totals["rows"])
    ck.expect_equal("staged rows == expected dim_date rows", n, EXPECTED_ROWS["dim_date"])
    ck.expect_equal("distinct d == rows", d_dist, n)
    ck.expect_equal("distinct calendar_date == rows", date_dist, n)

    _compare_totals(ck, "calendar", {k: v for k, v in source_totals.items() if k != "rows"},
                    _calendar_db_totals(conn))

    (nulls,) = _one(conn,
        "SELECT COALESCE(SUM(calendar_date IS NULL OR wm_yr_wk IS NULL OR weekday IS NULL "
        "OR wday IS NULL OR `month` IS NULL OR `year` IS NULL OR d IS NULL "
        "OR snap_CA IS NULL OR snap_TX IS NULL OR snap_WI IS NULL), 0) FROM stg_calendar")
    ck.expect_zero("rows with NULL in a required column", nulls)

    (bad_d,) = _one(conn, "SELECT COUNT(*) FROM stg_calendar WHERE d NOT REGEXP '^d_[1-9][0-9]*$'")
    ck.expect_zero("d not matching ^d_[1-9][0-9]*$", bad_d)

    bad_wday, bad_month, bad_snap, e1, e2, e2n1 = _one(conn,
        "SELECT COALESCE(SUM(wday NOT BETWEEN 1 AND 7),0), "
        "COALESCE(SUM(`month` NOT BETWEEN 1 AND 12),0), "
        "COALESCE(SUM(snap_CA NOT IN (0,1) OR snap_TX NOT IN (0,1) OR snap_WI NOT IN (0,1)),0), "
        "COALESCE(SUM((event_name_1 IS NULL) <> (event_type_1 IS NULL)),0), "
        "COALESCE(SUM((event_name_2 IS NULL) <> (event_type_2 IS NULL)),0), "
        "COALESCE(SUM(event_name_2 IS NOT NULL AND event_name_1 IS NULL),0) FROM stg_calendar")
    ck.expect_zero("wday outside 1..7", bad_wday)
    ck.expect_zero("month outside 1..12", bad_month)
    ck.expect_zero("snap flag not 0/1", bad_snap)
    ck.expect_zero("event_1 name/type not paired", e1)
    ck.expect_zero("event_2 name/type not paired", e2)
    ck.expect_zero("event_2 present without event_1", e2n1)

    elt = ", ".join(f"'{w}'" for w in WEEKDAY_BY_WDAY)
    wd_map, wd_name, my_bad = _one(conn,
        f"SELECT COALESCE(SUM(weekday <> ELT(wday, {elt})),0), "
        f"COALESCE(SUM(weekday <> DAYNAME(calendar_date)),0), "
        f"COALESCE(SUM(`month` <> MONTH(calendar_date) OR `year` <> YEAR(calendar_date)),0) "
        f"FROM stg_calendar WHERE wday BETWEEN 1 AND 7")
    ck.expect_zero("weekday text inconsistent with wday (1=Saturday .. 7=Friday)", wd_map)
    ck.expect_zero("weekday text inconsistent with calendar_date", wd_name)
    ck.expect_zero("month/year inconsistent with calendar_date", my_bad)

    (max_wk, len_d, len_wd, len_en1, len_en2, len_et1, len_et2) = _one(conn,
        "SELECT MAX(wm_yr_wk), MAX(CHAR_LENGTH(d)), MAX(CHAR_LENGTH(weekday)), "
        "COALESCE(MAX(CHAR_LENGTH(event_name_1)),0), COALESCE(MAX(CHAR_LENGTH(event_name_2)),0), "
        "COALESCE(MAX(CHAR_LENGTH(event_type_1)),0), COALESCE(MAX(CHAR_LENGTH(event_type_2)),0) "
        "FROM stg_calendar")
    ck.add("wm_yr_wk fits SMALLINT UNSIGNED (<=65535)", max_wk <= 65535, f"max={max_wk}")
    ck.add("lengths fit target columns", len_d <= 8 and len_wd <= 9 and len_en1 <= 50
           and len_en2 <= 50 and len_et1 <= 20 and len_et2 <= 20,
           f"d={len_d}, weekday={len_wd}, ev_name={len_en1}/{len_en2}, ev_type={len_et1}/{len_et2}")

    min_n, max_n = _one(conn, "SELECT MIN(CAST(SUBSTRING(d,3) AS UNSIGNED)), "
                              "MAX(CAST(SUBSTRING(d,3) AS UNSIGNED)) FROM stg_calendar")
    ck.add("day numbers run 1..rows", min_n == 1 and max_n == n, f"min={min_n}, max={max_n}")

    (gaps, wk_back) = _one(conn,
        "SELECT COALESCE(SUM(prev_n IS NOT NULL AND (n <> prev_n + 1 "
        "OR calendar_date <> DATE_ADD(prev_date, INTERVAL 1 DAY))),0), "
        "COALESCE(SUM(prev_wk IS NOT NULL AND wm_yr_wk < prev_wk),0) FROM ("
        "  SELECT n, calendar_date, wm_yr_wk, LAG(n) OVER w AS prev_n, "
        "         LAG(calendar_date) OVER w AS prev_date, LAG(wm_yr_wk) OVER w AS prev_wk"
        "  FROM (SELECT CAST(SUBSTRING(d,3) AS UNSIGNED) AS n, calendar_date, wm_yr_wk "
        "        FROM stg_calendar) s WINDOW w AS (ORDER BY n)) t")
    ck.expect_zero("day-number or date gaps", gaps)
    ck.expect_zero("wm_yr_wk decreasing as the date increases", wk_back)

    weeks, short_weeks = _one(conn,
        "SELECT COUNT(*), COALESCE(SUM(c <> 7 AND mx <> (SELECT MAX(CAST(SUBSTRING(d,3) AS UNSIGNED)) "
        "FROM stg_calendar)), 0) FROM (SELECT wm_yr_wk, COUNT(*) AS c, "
        "MAX(CAST(SUBSTRING(d,3) AS UNSIGNED)) AS mx FROM stg_calendar GROUP BY wm_yr_wk) x")
    ck.expect_equal("distinct weeks == expected dim_week rows", weeks, EXPECTED_ROWS["dim_week"])
    ck.expect_zero("weeks (other than the last) that do not have exactly 7 days", short_weeks)

    min_wk, max_wk2 = _one(conn, "SELECT MIN(wm_yr_wk), MAX(wm_yr_wk) FROM stg_calendar")
    ck.add("wm_yr_wk range matches M5 (11101..11621)",
           (min_wk, max_wk2) == (EXPECTED_MIN_WEEK, EXPECTED_MAX_WEEK), f"min={min_wk}, max={max_wk2}")

    first_d, last_d = _one(conn, "SELECT MIN(calendar_date), MAX(calendar_date) FROM stg_calendar")
    ck.add("first/last date match M5",
           (first_d.isoformat(), last_d.isoformat()) == (EXPECTED_FIRST_DATE, EXPECTED_LAST_DATE),
           f"first={first_d}, last={last_d}")
    (d1941,) = _one(conn, "SELECT MAX(calendar_date) FROM stg_calendar WHERE d = 'd_1941'")
    ck.add("d_1941 is the last evaluation day (2016-05-22)",
           d1941 is not None and d1941.isoformat() == EXPECTED_D1941_DATE, f"d_1941={d1941}")
    return ck


def stage_calendar(conn, audit: Audit) -> int:
    source_totals = calendar_source_totals(CALENDAR_CSV)
    source_rows = source_totals["rows"]
    if source_rows != _count_csv_rows(CALENDAR_CSV):
        raise LoadError("calendar.csv: two independent row counts disagree")
    load_id = audit.start("stg_calendar", "full", rows_staged=source_rows)
    cur = conn.cursor()
    try:
        cur.execute("TRUNCATE TABLE stg_calendar")           # staging only; DDL commits
        loaded = load_local_infile(conn, "stg_calendar", CALENDAR_CSV,
                                   CALENDAR_COLUMNS_SQL, CALENDAR_SET_SQL)
        actual = scalar(cur, "SELECT COUNT(*) FROM stg_calendar")
        if not (loaded == actual == source_rows):
            raise LoadError(f"stg_calendar row mismatch: source={source_rows}, "
                            f"server reported={loaded}, in table={actual}")
        check_stg_calendar(conn, source_totals).raise_if_failed()
        audit.complete(load_id, actual)
        conn.commit()
        return actual
    except Exception as exc:
        safe_rollback(conn)
        audit.fail(load_id, f"{type(exc).__name__}: {exc}")
        raise
    finally:
        cur.close()


# --------------------------------------------------------------------------
# 2b. Publish dim_week, dim_date
# --------------------------------------------------------------------------
DIM_WEEK_SQL = """
INSERT INTO dim_week (wm_yr_wk)
SELECT DISTINCT c.wm_yr_wk
FROM stg_calendar c
WHERE NOT EXISTS (SELECT 1 FROM dim_week w WHERE w.wm_yr_wk = c.wm_yr_wk)
ORDER BY c.wm_yr_wk
"""

DIM_DATE_SQL = """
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
ORDER BY CAST(SUBSTRING(c.d, 3) AS UNSIGNED)
"""

_DATE_ATTRS = ["calendar_date", "wm_yr_wk", "weekday", "wday", "`month`", "`year`",
               "event_name_1", "event_type_1", "event_name_2", "event_type_2",
               "snap_CA", "snap_TX", "snap_WI"]


def _check_calendar_dims(conn, final: bool) -> CheckList:
    """Reconcile dim_date / dim_week with stg_calendar.
    final=False (BEFORE publishing): rows that already exist must equal the source and the
    dimension must contain nothing the source does not - otherwise we refuse to add rows
    on top of a discrepancy.  final=True (AFTER): additionally nothing may be missing."""
    ck = CheckList("dim_date/dim_week vs stg_calendar (" + ("after" if final else "before") + " publish)")
    same = " AND ".join(f"x.{c} <=> c.{c}" for c in _DATE_ATTRS)
    (extra,) = _one(conn, "SELECT COUNT(*) FROM dim_date x "
                          "WHERE NOT EXISTS (SELECT 1 FROM stg_calendar c WHERE c.d = x.d)")
    (drift,) = _one(conn, f"SELECT COUNT(*) FROM stg_calendar c JOIN dim_date x ON x.d = c.d "
                          f"WHERE NOT ({same})")
    (wk_extra,) = _one(conn, "SELECT COUNT(*) FROM dim_week w WHERE NOT EXISTS "
                             "(SELECT 1 FROM stg_calendar c WHERE c.wm_yr_wk = w.wm_yr_wk)")
    ck.expect_zero("dim_date days not in source", extra)
    ck.expect_zero("dim_date rows whose attributes differ from source", drift)
    ck.expect_zero("dim_week weeks not in source", wk_extra)
    if final:
        (missing,) = _one(conn, "SELECT COUNT(*) FROM stg_calendar c "
                                "WHERE NOT EXISTS (SELECT 1 FROM dim_date x WHERE x.d = c.d)")
        (wk_missing,) = _one(conn, "SELECT COUNT(*) FROM (SELECT DISTINCT wm_yr_wk FROM stg_calendar) c "
                                   "WHERE NOT EXISTS (SELECT 1 FROM dim_week w WHERE w.wm_yr_wk = c.wm_yr_wk)")
        ck.expect_zero("source days missing from dim_date", missing)
        ck.expect_zero("source weeks missing from dim_week", wk_missing)
    return ck


def publish_calendar_dims(conn, audit: Audit) -> Dict[str, int]:
    (staged,) = _one(conn, "SELECT COUNT(*) FROM stg_calendar")
    (staged_weeks,) = _one(conn, "SELECT COUNT(DISTINCT wm_yr_wk) FROM stg_calendar")
    _check_calendar_dims(conn, final=False).raise_if_failed()
    conn.commit()
    published = {
        "dim_week": _publish(conn, audit, "dim_week", "full", staged_weeks, DIM_WEEK_SQL),
        "dim_date": _publish(conn, audit, "dim_date", "full", staged, DIM_DATE_SQL),
    }
    _check_calendar_dims(conn, final=True).raise_if_failed()
    conn.commit()                                            # end the read snapshot
    return published


# --------------------------------------------------------------------------
# 3a. Item-store attributes -> stg_item_store
# --------------------------------------------------------------------------
ITEM_STORE_COLS = ["item_id", "dept_id", "cat_id", "store_id", "state_id"]


def extract_item_store_csv(src: Path, dst: Path) -> Tuple[int, Dict]:
    """Read ONLY the 5 attribute columns of the wide sales CSV (the 1,941 day columns are
    never held in memory) and write them as a small CSV. Returns (rows, control totals).
    skip_blank_lines=False: a blank line becomes an empty row that the staging checks reject,
    instead of being dropped silently by pandas."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    raw_rows = _count_data_lines(src)
    df = pd.read_csv(src, usecols=ITEM_STORE_COLS, dtype=str, keep_default_na=False,
                     skip_blank_lines=False, encoding="utf-8-sig")[ITEM_STORE_COLS]
    if len(df) != raw_rows:
        raise LoadError(f"{src.name}: raw line count ({raw_rows}) != parsed rows ({len(df)}); "
                        f"a parser skipped or merged lines.")
    totals: Dict = {"rows": len(df)}
    for c in ITEM_STORE_COLS:
        totals[f"{c}_chars"] = int(df[c].str.len().sum())
        totals[f"{c}_distinct"] = int(df[c].nunique())
    df.to_csv(dst, index=False, lineterminator="\n")
    return len(df), totals


def _item_store_db_totals(conn) -> Dict:
    exprs = []
    for c in ITEM_STORE_COLS:
        exprs.append((f"{c}_chars", f"SUM(CHAR_LENGTH({c}))"))
        exprs.append((f"{c}_distinct", f"COUNT(DISTINCT CAST({c} AS BINARY))"))   # case-sensitive
    row = _one(conn, "SELECT " + ", ".join(e for _, e in exprs) + " FROM stg_item_store")
    return {name: val for (name, _), val in zip(exprs, row)}


def check_stg_item_store(conn, source_totals: Dict) -> CheckList:
    """Schema PART 8.2 + empty-value, prefix and control-total checks."""
    ck = CheckList("stg_item_store")
    rows, pairs, items, stores, depts, cats, states = _one(conn,
        "SELECT COUNT(*), COUNT(DISTINCT item_id, store_id), COUNT(DISTINCT item_id), "
        "COUNT(DISTINCT store_id), COUNT(DISTINCT dept_id), COUNT(DISTINCT cat_id), "
        "COUNT(DISTINCT state_id) FROM stg_item_store")
    ck.expect_equal("staged rows == source CSV rows", rows, source_totals["rows"])
    ck.expect_equal("staged rows == expected series", rows, EXPECTED_ROWS["stg_item_store"])
    ck.expect_equal("distinct item-store pairs == rows (no duplicates)", pairs, rows)
    ck.expect_equal("distinct items", items, EXPECTED_ROWS["dim_product"])
    ck.expect_equal("distinct stores", stores, EXPECTED_ROWS["dim_store"])
    ck.expect_equal("distinct departments", depts, EXPECTED_DEPARTMENTS)
    ck.expect_equal("distinct categories", cats, EXPECTED_CATEGORIES)
    ck.expect_equal("distinct states", states, EXPECTED_STATES)

    _compare_totals(ck, "item_store", {k: v for k, v in source_totals.items() if k != "rows"},
                    _item_store_db_totals(conn))

    # MySQL's default collation (utf8mb4_0900_ai_ci) is case- and accent-INSENSITIVE, so
    # unique keys and DISTINCT would silently merge 'FOODS_1_001' and 'foods_1_001'.
    # Case-sensitive and case-insensitive distinct counts must therefore be identical.
    for col in ITEM_STORE_COLS:
        ci, cs = _one(conn, f"SELECT COUNT(DISTINCT {col}), COUNT(DISTINCT CAST({col} AS BINARY)) "
                            f"FROM stg_item_store")
        ck.add(f"{col}: no values that differ only by case/accents", ci == cs,
               f"case-insensitive distinct={ci}, exact distinct={cs}")

    (blank,) = _one(conn,
        "SELECT COALESCE(SUM(item_id IS NULL OR dept_id IS NULL OR cat_id IS NULL "
        "OR store_id IS NULL OR state_id IS NULL OR TRIM(item_id) = '' OR TRIM(dept_id) = '' "
        "OR TRIM(cat_id) = '' OR TRIM(store_id) = '' OR TRIM(state_id) = ''), 0) FROM stg_item_store")
    ck.expect_zero("rows with NULL or empty attribute", blank)

    (multi_item,) = _one(conn, "SELECT COUNT(*) FROM (SELECT item_id FROM stg_item_store "
                               "GROUP BY item_id HAVING COUNT(DISTINCT dept_id, cat_id) > 1) x")
    (multi_store,) = _one(conn, "SELECT COUNT(*) FROM (SELECT store_id FROM stg_item_store "
                                "GROUP BY store_id HAVING COUNT(DISTINCT state_id) > 1) x")
    (not_all_stores,) = _one(conn, "SELECT COUNT(*) FROM (SELECT item_id FROM stg_item_store "
                                   "GROUP BY item_id HAVING COUNT(*) <> 10) x")
    ck.expect_zero("items with more than one department/category", multi_item)
    ck.expect_zero("stores with more than one state", multi_store)
    ck.expect_zero("items not present in all 10 stores", not_all_stores)

    s_mis, i_mis, d_mis = _one(conn,
        "SELECT COALESCE(SUM(LEFT(store_id, 2) <> state_id),0), "
        "COALESCE(SUM(LEFT(item_id, CHAR_LENGTH(dept_id)) <> dept_id),0), "
        "COALESCE(SUM(LEFT(dept_id, CHAR_LENGTH(cat_id)) <> cat_id),0) FROM stg_item_store")
    ck.expect_zero("store/state prefix mismatches (CHECK ck_dim_store_state_prefix)", s_mis)
    ck.expect_zero("item/department prefix mismatches (CHECK ck_dim_product_item_dept)", i_mis)
    ck.expect_zero("department/category prefix mismatches (CHECK ck_dim_product_dept_cat)", d_mis)

    l_store, l_item, l_dept, l_cat, l_state = _one(conn,
        "SELECT MAX(CHAR_LENGTH(store_id)), MAX(CHAR_LENGTH(item_id)), MAX(CHAR_LENGTH(dept_id)), "
        "MAX(CHAR_LENGTH(cat_id)), MAX(CHAR_LENGTH(state_id)) FROM stg_item_store")
    ck.add("lengths fit target columns", l_store <= 10 and l_item <= 20 and l_dept <= 20
           and l_cat <= 20 and l_state <= 2,
           f"store={l_store}, item={l_item}, dept={l_dept}, cat={l_cat}, state={l_state}")
    return ck


def stage_item_store(conn, audit: Audit) -> int:
    tmp = TMP_DIR / "item_store.csv"
    source_rows, source_totals = extract_item_store_csv(SALES_EVAL_CSV, tmp)
    load_id = audit.start("stg_item_store", "full", rows_staged=source_rows)
    cur = conn.cursor()
    try:
        cur.execute("TRUNCATE TABLE stg_item_store")
        loaded = load_local_infile(conn, "stg_item_store", tmp,
                                   "(item_id, dept_id, cat_id, store_id, state_id)")
        actual = scalar(cur, "SELECT COUNT(*) FROM stg_item_store")
        if not (loaded == actual == source_rows):
            raise LoadError(f"stg_item_store row mismatch: source={source_rows}, "
                            f"server reported={loaded}, in table={actual}")
        check_stg_item_store(conn, source_totals).raise_if_failed()
        audit.complete(load_id, actual)
        conn.commit()
        return actual
    except Exception as exc:
        safe_rollback(conn)
        audit.fail(load_id, f"{type(exc).__name__}: {exc}")
        raise
    finally:
        cur.close()


# --------------------------------------------------------------------------
# 3b. Publish dim_store, dim_product  (EXPLICIT surrogate keys)
# --------------------------------------------------------------------------
DIM_STORE_SQL = """
INSERT INTO dim_store (store_key, store_id, state_id)
SELECT b.max_key + ROW_NUMBER() OVER (ORDER BY s.store_id), s.store_id, s.state_id
FROM (SELECT DISTINCT store_id, state_id FROM stg_item_store) s
CROSS JOIN (SELECT COALESCE(MAX(store_key), 0) AS max_key FROM dim_store) b
WHERE NOT EXISTS (SELECT 1 FROM dim_store x WHERE x.store_id = s.store_id)
ORDER BY s.store_id
"""

DIM_PRODUCT_SQL = """
INSERT INTO dim_product (product_key, item_id, dept_id, cat_id)
SELECT b.max_key + ROW_NUMBER() OVER (ORDER BY s.item_id), s.item_id, s.dept_id, s.cat_id
FROM (SELECT DISTINCT item_id, dept_id, cat_id FROM stg_item_store) s
CROSS JOIN (SELECT COALESCE(MAX(product_key), 0) AS max_key FROM dim_product) b
WHERE NOT EXISTS (SELECT 1 FROM dim_product x WHERE x.item_id = s.item_id)
ORDER BY s.item_id
"""


def _check_store_product_dims(conn, final: bool) -> CheckList:
    """Same before/after reconciliation as _check_calendar_dims, for stores and products."""
    ck = CheckList("dim_store/dim_product vs stg_item_store (" + ("after" if final else "before") + " publish)")
    (s_drift,) = _one(conn,
        "SELECT COUNT(*) FROM (SELECT DISTINCT store_id, state_id FROM stg_item_store) s "
        "JOIN dim_store d ON d.store_id = s.store_id WHERE d.state_id <> s.state_id")
    (s_extra,) = _one(conn, "SELECT COUNT(*) FROM dim_store d WHERE NOT EXISTS "
                            "(SELECT 1 FROM stg_item_store s WHERE s.store_id = d.store_id)")
    (p_drift,) = _one(conn,
        "SELECT COUNT(*) FROM (SELECT DISTINCT item_id, dept_id, cat_id FROM stg_item_store) s "
        "JOIN dim_product p ON p.item_id = s.item_id "
        "WHERE p.dept_id <> s.dept_id OR p.cat_id <> s.cat_id")
    (p_extra,) = _one(conn, "SELECT COUNT(*) FROM dim_product p WHERE NOT EXISTS "
                            "(SELECT 1 FROM stg_item_store s WHERE s.item_id = p.item_id)")
    ck.expect_zero("dim_store rows whose state differs from source", s_drift)
    ck.expect_zero("dim_store rows not in source", s_extra)
    ck.expect_zero("dim_product rows whose department/category differ from source", p_drift)
    ck.expect_zero("dim_product rows not in source", p_extra)
    if final:
        (s_missing,) = _one(conn, "SELECT COUNT(*) FROM (SELECT DISTINCT store_id FROM stg_item_store) s "
                                  "WHERE NOT EXISTS (SELECT 1 FROM dim_store d WHERE d.store_id = s.store_id)")
        (p_missing,) = _one(conn, "SELECT COUNT(*) FROM (SELECT DISTINCT item_id FROM stg_item_store) s "
                                  "WHERE NOT EXISTS (SELECT 1 FROM dim_product p WHERE p.item_id = s.item_id)")
        ck.expect_zero("source stores missing from dim_store", s_missing)
        ck.expect_zero("source items missing from dim_product", p_missing)
    return ck


def publish_store_product_dims(conn, audit: Audit) -> Dict[str, int]:
    (stores,) = _one(conn, "SELECT COUNT(DISTINCT store_id) FROM stg_item_store")
    (items,) = _one(conn, "SELECT COUNT(DISTINCT item_id) FROM stg_item_store")
    _check_store_product_dims(conn, final=False).raise_if_failed()
    conn.commit()
    published = {
        "dim_store": _publish(conn, audit, "dim_store", "full", stores, DIM_STORE_SQL),
        "dim_product": _publish(conn, audit, "dim_product", "full", items, DIM_PRODUCT_SQL),
    }
    _check_store_product_dims(conn, final=True).raise_if_failed()
    conn.commit()
    return published


# --------------------------------------------------------------------------
# 4. Post-load validation
# --------------------------------------------------------------------------
def validate_dimensions(conn) -> CheckList:
    ck = CheckList("dimension validation")
    for table in ("dim_week", "dim_date", "dim_store", "dim_product"):
        (n,) = _one(conn, f"SELECT COUNT(*) FROM {table}")
        ck.expect_equal(f"{table} row count", n, EXPECTED_ROWS[table])

    (d1,) = _one(conn, "SELECT COUNT(*) FROM (SELECT item_id FROM dim_product "
                       "GROUP BY item_id HAVING COUNT(*) > 1) x")
    (d2,) = _one(conn, "SELECT COUNT(*) FROM (SELECT store_id FROM dim_store "
                       "GROUP BY store_id HAVING COUNT(*) > 1) x")
    (d3,) = _one(conn, "SELECT COUNT(*) FROM (SELECT d FROM dim_date GROUP BY d HAVING COUNT(*) > 1) x")
    ck.expect_zero("duplicate item_id in dim_product", d1)
    ck.expect_zero("duplicate store_id in dim_store", d2)
    ck.expect_zero("duplicate d in dim_date", d3)

    (orphans,) = _one(conn, "SELECT COUNT(*) FROM dim_date d WHERE NOT EXISTS "
                            "(SELECT 1 FROM dim_week w WHERE w.wm_yr_wk = d.wm_yr_wk)")
    ck.expect_zero("dim_date.wm_yr_wk orphans (-> dim_week)", orphans)

    for table, key in (("dim_store", "store_key"), ("dim_product", "product_key"),
                       ("dim_date", "date_key")):
        mn, mx, n = _one(conn, f"SELECT MIN({key}), MAX({key}), COUNT(*) FROM {table}")
        ck.add(f"{table}.{key} contiguous 1..N", mn == 1 and mx == n, f"min={mn}, max={mx}, rows={n}")

    (gaps,) = _one(conn,
        "SELECT COUNT(*) FROM dim_date a JOIN dim_date b ON b.date_key = a.date_key + 1 "
        "WHERE b.calendar_date <> DATE_ADD(a.calendar_date, INTERVAL 1 DAY)")
    ck.expect_zero("dim_date calendar gaps", gaps)

    (depts, cats) = _one(conn, "SELECT COUNT(DISTINCT dept_id), COUNT(DISTINCT cat_id) FROM dim_product")
    ck.expect_equal("departments in dim_product", depts, EXPECTED_DEPARTMENTS)
    ck.expect_equal("categories in dim_product", cats, EXPECTED_CATEGORIES)
    (states,) = _one(conn, "SELECT COUNT(DISTINCT state_id) FROM dim_store")
    ck.expect_equal("states in dim_store", states, EXPECTED_STATES)
    return ck


# --------------------------------------------------------------------------
# Orchestration
# --------------------------------------------------------------------------
def run_dimensions(conn, audit: Audit) -> dict:
    log.info("STAGE 1: dimensions - start")
    day_cols = check_sales_header()
    log.info("Sales header OK: %d day columns", day_cols)

    staged_cal = stage_calendar(conn, audit)
    pub = publish_calendar_dims(conn, audit)

    staged_is = stage_item_store(conn, audit)
    pub.update(publish_store_product_dims(conn, audit))

    validate_dimensions(conn).raise_if_failed()
    conn.commit()                                            # end the read snapshot first

    cur = conn.cursor()                                      # schema PART 3: only after validation
    cur.execute("TRUNCATE TABLE stg_calendar")
    cur.execute("TRUNCATE TABLE stg_item_store")
    cur.close()
    log.info("STAGE 1: dimensions - complete")
    return {"stg_calendar_rows": staged_cal, "stg_item_store_rows": staged_is,
            "new_rows_published": pub}
