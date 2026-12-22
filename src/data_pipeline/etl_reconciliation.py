"""
etl_reconciliation.py
Stage 2: Validation vs evaluation sales reconciliation for the Cart ETL pipeline.

Location : <project root>/src/data_pipeline/etl_reconciliation.py
Purpose  : Prove that sales_train_validation.csv (d_1..d_1913) is identical, cell by
           cell, to the same days in sales_train_evaluation.csv, before the evaluation
           file is used as the single source for fact_sales.

Rules    : * Read-only on the source files. They are never modified.
           * No MySQL connection and no audit-table writes.
           * Records are matched on item_id + store_id (never on row order or id).
           * Memory-efficient: only key columns, then batches of day columns, are read.
           * The only file written is reports/sales_reconciliation_report.txt.
             A report from an earlier run is removed at start, so a stale PASSED
             report can never be mistaken for the result of a failed run.
           * Exit code 0 = reconciled; 1 = failure or differences; 2 = unexpected error
             (or the report could not be written for an otherwise passing run).

Run      : python src\\data_pipeline\\etl_reconciliation.py
Report   : reports/sales_reconciliation_report.txt
"""
from __future__ import annotations

import csv
import os
import platform
import sys
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from etl_checks import EtlError, ValidationError
from etl_config import (
    EXPECTED_EVAL_DAYS,
    EXPECTED_SERIES,
    EXPECTED_VALID_DAYS,
    REPORT_DIR,
    SALES_EVAL_CSV,
    SALES_ID_COLUMNS,
    SALES_VALID_CSV,
)

REPORT_PATH = REPORT_DIR / "sales_reconciliation_report.txt"
REPORT_TMP_PATH = REPORT_DIR / "sales_reconciliation_report.txt.tmp"
KEY_COLUMNS = ("item_id", "store_id")
KEY_SEP = "|"
BATCH_DAYS = 100          # day columns per pass (project rule: 50-100)
MAX_SAMPLES = 50          # sample differing cells kept for the report
MAX_LISTED_KEYS = 50      # missing / duplicate keys listed in the report
ENCODING = "utf-8-sig"    # tolerate an optional BOM on the first header cell
READ_ERRORS = (ValueError, OSError, pd.errors.ParserError)  # includes decode/empty-data errors

VALID_LABEL = "validation"
EVAL_LABEL = "evaluation"

# Invalid-cell categories tracked per file (order = order used in the report).
#   blank_or_nan : NaN cells (blank CSV cells are parsed as NaN)
#   non_finite   : every cell that is not finite: NaN, +inf and -inf
#                  (a superset of blank_or_nan)
#   negative     : finite cells below zero
#   non_integer  : finite cells with a fractional part
INVALID_KINDS = ("blank_or_nan", "non_finite", "negative", "non_integer")
INVALID_LABELS = {
    "blank_or_nan": "blank/NaN",
    "non_finite": "non-finite (NaN/+inf/-inf)",
    "negative": "negative",
    "non_integer": "non-integer",
}


# --------------------------------------------------------------------------
# Data containers
# --------------------------------------------------------------------------
@dataclass
class KeySet:
    """Keys of one sales file, with duplicate handling."""
    label: str
    rows: int
    blank_keys: int
    all_unique: pd.Index        # every distinct key (including ones that are duplicated)
    unique_keys: pd.Index       # keys that occur exactly once
    row_pos: np.ndarray         # file row position of each entry in unique_keys
    dup_keys: list[str]         # keys that occur more than once
    dup_rows: int               # total rows belonging to duplicated keys


@dataclass
class Result:
    started: datetime
    failures: list[str] = field(default_factory=list)
    fatal: str | None = None
    completed: bool = False            # True only after every phase and the verdict ran
    keys_reconciled: bool = False
    report_error: str | None = None
    file_info: dict[str, dict] = field(default_factory=dict)
    keysets: dict[str, KeySet] = field(default_factory=dict)
    missing_in_eval: list[str] = field(default_factory=list)
    extra_in_eval: list[str] = field(default_factory=list)
    matched: int = 0
    days_compared: int = 0
    batches: int = 0
    compared_cells: int = 0
    differing_cells: int = 0
    differing_series: int = 0
    day_diffs: dict[str, int] = field(default_factory=dict)
    samples: list[tuple] = field(default_factory=list)
    invalid: dict[str, dict[str, int]] = field(default_factory=dict)
    total_valid: int = 0
    total_eval: int = 0
    elapsed: float = 0.0


# --------------------------------------------------------------------------
# Phase A / B: files and headers
# --------------------------------------------------------------------------
def check_file_exists(label: str, path: Path, res: Result) -> None:
    try:
        is_file = path.is_file()
        st = path.stat() if is_file else None
    except OSError as exc:
        raise ValidationError(f"{label} source file cannot be accessed: {path} ({exc})") from exc
    if not is_file or st is None:
        raise ValidationError(f"{label} source file not found: {path}")
    if st.st_size == 0:
        raise ValidationError(f"{label} source file is empty: {path}")
    res.file_info[label] = {
        "path": str(path),
        "size_bytes": st.st_size,
        "modified": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
    }


def read_header(path: Path) -> list[str]:
    try:
        with open(path, "r", encoding=ENCODING, newline="") as fh:
            return next(csv.reader(fh))
    except StopIteration:
        raise ValidationError(f"No header line found in {path}") from None
    except (OSError, UnicodeError, csv.Error) as exc:
        raise ValidationError(f"Cannot read the header of {path}: {exc}") from exc


def _preview(items: list[str], n: int = 10) -> str:
    if not items:
        return "none"
    text = ", ".join(items[:n])
    return text + (f", ... (+{len(items) - n:,} more)" if len(items) > n else "")


def validate_header(label: str, path: Path, expected_days: int, res: Result) -> list[str]:
    """Return the list of day columns after validating the header strictly."""
    header = read_header(path)
    n_id = len(SALES_ID_COLUMNS)
    if header[:n_id] != list(SALES_ID_COLUMNS):
        raise ValidationError(
            f"{label}: first {n_id} columns are {header[:n_id]}, expected {list(SALES_ID_COLUMNS)}"
        )
    if len(set(header)) != len(header):
        seen: set[str] = set()
        dupes = sorted({c for c in header if c in seen or seen.add(c)})
        raise ValidationError(f"{label}: duplicate column names in header: {_preview(dupes)}")
    day_cols = header[n_id:]
    expected = [f"d_{i}" for i in range(1, expected_days + 1)]
    if day_cols != expected:
        have, want = set(day_cols), set(expected)
        missing = [c for c in expected if c not in have]
        extra = [c for c in day_cols if c not in want]
        if missing or extra or len(day_cols) != len(expected):
            raise ValidationError(
                f"{label}: expected exactly d_1..d_{expected_days} ({len(expected):,} columns), "
                f"found {len(day_cols):,}; missing: {_preview(missing)}; unexpected: {_preview(extra)}"
            )
        bad = next(i for i, (a, b) in enumerate(zip(day_cols, expected)) if a != b)
        raise ValidationError(
            f"{label}: day columns out of sequence at position {bad + 1}: "
            f"found '{day_cols[bad]}', expected '{expected[bad]}'"
        )
    res.file_info[label].update(
        n_columns=len(header), n_day_columns=len(day_cols),
        first_day=day_cols[0], last_day=day_cols[-1],
    )
    return day_cols


# --------------------------------------------------------------------------
# Phase C / D: keys
# --------------------------------------------------------------------------
def load_keys(label: str, path: Path) -> KeySet:
    """Read ONLY item_id and store_id; build the item_id|store_id key."""
    try:
        df = pd.read_csv(
            path, usecols=list(KEY_COLUMNS), dtype=str,
            encoding=ENCODING, keep_default_na=False,
        )
    except READ_ERRORS as exc:
        raise ValidationError(f"{label}: cannot read key columns: {exc}") from exc

    # The composite key is item_id|store_id; a '|' inside either part would make it ambiguous.
    sep_rows = int((df["item_id"].str.contains(KEY_SEP, regex=False)
                    | df["store_id"].str.contains(KEY_SEP, regex=False)).sum())
    if sep_rows:
        raise ValidationError(
            f"{label}: {sep_rows:,} rows contain '{KEY_SEP}' inside item_id or store_id; "
            "the composite key would be ambiguous"
        )

    blank = int(((df["item_id"].str.strip() == "") | (df["store_id"].str.strip() == "")).sum())
    keys = pd.Index((df["item_id"] + KEY_SEP + df["store_id"]).tolist(), dtype=object)
    del df

    dup_mask = np.asarray(keys.duplicated(keep=False))
    dup_keys = sorted(set(keys[dup_mask]))
    return KeySet(
        label=label,
        rows=len(keys),
        blank_keys=blank,
        all_unique=keys.unique(),
        unique_keys=keys[~dup_mask],
        row_pos=np.flatnonzero(~dup_mask),
        dup_keys=dup_keys,
        dup_rows=int(dup_mask.sum()),
    )


def reconcile_keys(res: Result) -> tuple[pd.Index, np.ndarray, np.ndarray]:
    """Return (matched keys, row positions in validation, row positions in evaluation)."""
    v, e = res.keysets[VALID_LABEL], res.keysets[EVAL_LABEL]

    res.missing_in_eval = sorted(v.all_unique.difference(e.all_unique))
    res.extra_in_eval = sorted(e.all_unique.difference(v.all_unique))

    # Only keys that occur exactly once in BOTH files are compared (duplicates are excluded).
    common = v.unique_keys.intersection(e.unique_keys)
    pos_v = v.row_pos[v.unique_keys.get_indexer(common)]
    pos_e = e.row_pos[e.unique_keys.get_indexer(common)]
    res.matched = len(common)
    res.keys_reconciled = True
    return common, pos_v, pos_e


# --------------------------------------------------------------------------
# Phase E: value comparison
# --------------------------------------------------------------------------
def read_day_block(label: str, path: Path, cols: list[str], expected_rows: int) -> np.ndarray:
    """Read only `cols` from the file as float64 (exact for integers; NaN stays visible)."""
    try:
        frame = pd.read_csv(
            path, usecols=cols, dtype=np.float64, encoding=ENCODING, engine="c",
        )
    except READ_ERRORS as exc:
        raise ValidationError(
            f"{label}: cannot parse day columns {cols[0]}..{cols[-1]} as numbers: {exc}"
        ) from exc
    block = frame[cols].to_numpy()          # columns selected by name, in header order
    del frame
    if block.shape[0] != expected_rows:
        raise ValidationError(
            f"{label}: batch {cols[0]}..{cols[-1]} returned {block.shape[0]} rows, "
            f"expected {expected_rows}"
        )
    return block


def count_invalid(label: str, block: np.ndarray, res: Result) -> None:
    """Count invalid cells across ALL rows of the block.

    * blank_or_nan : NaN cells.
    * non_finite   : NaN, +inf and -inf (np.isfinite is False).
    * negative / non_integer are evaluated on finite cells only, so infinities and
      NaN never reach np.floor or the comparisons (no NumPy warnings). Each infinity
      is therefore reported once, as non-finite.
    """
    finite = np.isfinite(block)
    inv = res.invalid.setdefault(label, dict.fromkeys(INVALID_KINDS, 0))
    inv["blank_or_nan"] += int(np.isnan(block).sum())
    inv["non_finite"] += int((~finite).sum())
    finite_vals = block[finite]
    inv["negative"] += int((finite_vals < 0).sum())
    inv["non_integer"] += int((np.floor(finite_vals) != finite_vals).sum())


def finite_total(block: np.ndarray, label: str) -> int:
    """Sum of the finite cells only, as an int; never raises on NaN or +/-inf.

    Non-finite cells are excluded here and are reported as failures by count_invalid().
    """
    total = float(np.sum(block, where=np.isfinite(block), dtype=np.float64))
    if not np.isfinite(total):
        raise ValidationError(f"{label}: control total overflowed float64")
    return int(round(total))


def fmt_value(x: float) -> str:
    if np.isnan(x):
        return "NaN"
    if np.isinf(x):
        return "+inf" if x > 0 else "-inf"
    return str(int(x)) if float(x).is_integer() else repr(float(x))


def compare_values(
    day_cols: list[str], common: pd.Index, pos_v: np.ndarray, pos_e: np.ndarray, res: Result
) -> None:
    v_rows = res.keysets[VALID_LABEL].rows
    e_rows = res.keysets[EVAL_LABEL].rows
    series_differs = np.zeros(len(common), dtype=bool)
    total_batches = (len(day_cols) + BATCH_DAYS - 1) // BATCH_DAYS
    t0 = time.perf_counter()

    for b_idx, start in enumerate(range(0, len(day_cols), BATCH_DAYS), start=1):
        cols = day_cols[start:start + BATCH_DAYS]

        # One batch of day columns per file; never more than 2 x (rows x BATCH_DAYS) floats.
        vblock = read_day_block(VALID_LABEL, SALES_VALID_CSV, cols, v_rows)
        count_invalid(VALID_LABEL, vblock, res)
        a = vblock[pos_v]            # matched series, validation file
        del vblock

        eblock = read_day_block(EVAL_LABEL, SALES_EVAL_CSV, cols, e_rows)
        count_invalid(EVAL_LABEL, eblock, res)
        b = eblock[pos_e]            # same series, evaluation file
        del eblock

        # NaN vs NaN is not a difference here (it is reported as an invalid cell instead).
        diff = (a != b) & ~(np.isnan(a) & np.isnan(b))
        n_diff = int(diff.sum())
        res.compared_cells += int(a.size)
        res.differing_cells += n_diff
        res.total_valid += finite_total(a, VALID_LABEL)
        res.total_eval += finite_total(b, EVAL_LABEL)

        if n_diff:
            series_differs |= diff.any(axis=1)
            per_day = diff.sum(axis=0)
            for j in np.flatnonzero(per_day):
                res.day_diffs[cols[j]] = int(per_day[j])
            room = MAX_SAMPLES - len(res.samples)
            if room > 0:
                rows_i, cols_i = np.nonzero(diff)
                for r, c in zip(rows_i[:room], cols_i[:room]):
                    res.samples.append(
                        (common[r], cols[c], fmt_value(a[r, c]), fmt_value(b[r, c]))
                    )
                del rows_i, cols_i
        del a, b, diff

        res.differing_series = int(series_differs.sum())
        res.batches = b_idx
        res.days_compared += len(cols)
        print(
            f"  batch {b_idx:>2}/{total_batches}  {cols[0]}..{cols[-1]}  "
            f"differing cells so far: {res.differing_cells:,}  "
            f"[{time.perf_counter() - t0:,.0f}s]",
            flush=True,
        )


# --------------------------------------------------------------------------
# Verdict
# --------------------------------------------------------------------------
def evaluate_failures(res: Result) -> None:
    for label in (VALID_LABEL, EVAL_LABEL):
        ks = res.keysets.get(label)
        if ks is None:
            res.failures.append(f"{label}: keys were not loaded")
            continue
        if ks.rows != EXPECTED_SERIES:
            res.failures.append(f"{label}: {ks.rows:,} rows, expected {EXPECTED_SERIES:,}")
        if ks.blank_keys:
            res.failures.append(f"{label}: {ks.blank_keys:,} rows with a blank item_id or store_id")
        if ks.dup_keys:
            res.failures.append(
                f"{label}: {len(ks.dup_keys):,} duplicate keys ({ks.dup_rows:,} rows); "
                "excluded from comparison"
            )
    if res.missing_in_eval:
        res.failures.append(f"{len(res.missing_in_eval):,} keys in validation are missing from evaluation")
    if res.extra_in_eval:
        res.failures.append(f"{len(res.extra_in_eval):,} keys in evaluation are not in validation")
    if res.matched == 0:
        res.failures.append("no matched keys; nothing could be compared")
    for label, inv in res.invalid.items():
        for kind in INVALID_KINDS:
            n = inv[kind]
            if n:
                res.failures.append(
                    f"{label}: {n:,} {INVALID_LABELS[kind]} cells in d_1..d_{EXPECTED_VALID_DAYS}"
                )
    if res.matched:
        expected_cells = res.matched * EXPECTED_VALID_DAYS
        if res.days_compared != EXPECTED_VALID_DAYS:
            res.failures.append(
                f"compared {res.days_compared:,} days, expected {EXPECTED_VALID_DAYS:,}"
            )
        if res.compared_cells != expected_cells:
            res.failures.append(
                f"compared cells {res.compared_cells:,} != matched x days {expected_cells:,}"
            )
        if res.differing_cells:
            res.failures.append(
                f"{res.differing_cells:,} differing cells across {res.differing_series:,} series"
            )
        if res.total_valid != res.total_eval:
            res.failures.append(
                f"control totals differ: validation {res.total_valid:,} vs evaluation {res.total_eval:,}"
            )


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------
BAR = "=" * 78


def _section(title: str) -> str:
    return f"-- {title} ".ljust(78, "-")


def _count(ks: KeySet | None, getter) -> str:
    return "not loaded" if ks is None else f"{getter(ks):,}"


def render_report(res: Result) -> str:
    """Render the report. Safe for any combination of loaded / missing keysets."""
    ok = res.completed and res.fatal is None and not res.failures
    v = res.keysets.get(VALID_LABEL)
    e = res.keysets.get(EVAL_LABEL)
    result_text = (
        f"PASSED - validation and evaluation agree on d_1..d_{EXPECTED_VALID_DAYS}" if ok else "FAILED"
    )

    L: list[str] = [BAR, "CART SALES RECONCILIATION REPORT  (Stage 2)", BAR]
    L += [
        f"Run started     : {res.started:%Y-%m-%d %H:%M:%S}",
        f"Elapsed         : {res.elapsed:,.1f} s",
        f"Python / pandas : {platform.python_version()} / {pd.__version__} (numpy {np.__version__})",
        f"Batch size      : {BATCH_DAYS} day columns",
        "Match key       : item_id + store_id (row order and id are NOT used)",
        "",
        f"RESULT          : {result_text}",
        "",
    ]

    # ---- source files -------------------------------------------------------
    L.append(_section("Source files"))
    for label in (VALID_LABEL, EVAL_LABEL):
        info = res.file_info.get(label)
        if not info:
            L.append(f"{label:<11}: not checked")
            continue
        L.append(f"{label:<11}: {info['path']}")
        L.append(f"             size {info['size_bytes']:,} bytes | modified {info['modified']}")
        if "n_columns" in info:
            L.append(
                f"             {info['n_columns']:,} columns | day columns "
                f"{info['first_day']}..{info['last_day']} ({info['n_day_columns']:,})"
            )
        else:
            L.append("             header not validated")
    L.append(
        f"Evaluation-only days d_{EXPECTED_VALID_DAYS + 1}..d_{EXPECTED_EVAL_DAYS} "
        f"({EXPECTED_EVAL_DAYS - EXPECTED_VALID_DAYS:,} days) are header-validated but not "
        "compared (no validation counterpart)."
    )
    L.append("")

    # ---- keys ---------------------------------------------------------------
    L.append(_section("Records and keys"))
    if v is None and e is None:
        L.append("Keys were not loaded (the run stopped before key discovery).")
    else:
        L += [
            f"Total records, validation file        : {_count(v, lambda k: k.rows)}",
            f"Total records, evaluation file        : {_count(e, lambda k: k.rows)}",
            f"Expected series                       : {EXPECTED_SERIES:,}",
            f"Blank keys (validation / evaluation)  : "
            f"{_count(v, lambda k: k.blank_keys)} / {_count(e, lambda k: k.blank_keys)}",
            f"Duplicate keys (validation / eval.)   : "
            f"{_count(v, lambda k: len(k.dup_keys))} / {_count(e, lambda k: len(k.dup_keys))}",
        ]
        if res.keys_reconciled:
            L += [
                f"Matched records (unique in both)      : {res.matched:,}",
                f"Missing from evaluation               : {len(res.missing_in_eval):,}",
                f"Extra in evaluation (not in validation): {len(res.extra_in_eval):,}",
            ]
        else:
            L.append("Key reconciliation was not performed (both key sets are needed).")
        L.append("")
        listings = []
        if res.keys_reconciled:
            listings += [
                ("Missing from evaluation", res.missing_in_eval),
                ("Extra in evaluation", res.extra_in_eval),
            ]
        if v is not None:
            listings.append(("Duplicate keys, validation", v.dup_keys))
        if e is not None:
            listings.append(("Duplicate keys, evaluation", e.dup_keys))
        for title, items in listings:
            if items:
                L.append(f"{title} (first {min(len(items), MAX_LISTED_KEYS)} of {len(items):,}):")
                L += [f"  {k}" for k in items[:MAX_LISTED_KEYS]]
                L.append("")
    if L[-1] != "":
        L.append("")

    # ---- value comparison ---------------------------------------------------
    if res.batches == 0:
        L.append(_section("Value comparison"))
        L.append("Value comparison was not performed.")
        L.append("")
    else:
        L.append(_section("Value comparison" + ("" if res.completed else " (INCOMPLETE)")))
        L += [
            f"Days compared                         : {res.days_compared:,} (d_1..d_{EXPECTED_VALID_DAYS})",
            f"Batches processed                     : {res.batches:,}",
            f"Compared cells                        : {res.compared_cells:,}",
            f"Expected compared cells               : {res.matched * EXPECTED_VALID_DAYS:,}  "
            f"(matched x {EXPECTED_VALID_DAYS})",
            f"Differing cells                       : {res.differing_cells:,}",
            f"Series with at least one difference   : {res.differing_series:,}",
            f"Days with at least one difference     : {len(res.day_diffs):,}",
            "",
            f"Control totals over matched series (units sold, finite cells only, d_1..d_{EXPECTED_VALID_DAYS}):",
            f"  validation file                     : {res.total_valid:,}",
            f"  evaluation file                     : {res.total_eval:,}",
            "",
        ]
        if res.invalid:
            L.append(f"Invalid cells (all rows, d_1..d_{EXPECTED_VALID_DAYS}):")
            for label, inv in res.invalid.items():
                L.append(
                    f"  {label:<11}: "
                    + " | ".join(f"{INVALID_LABELS[k]} {inv[k]:,}" for k in INVALID_KINDS)
                )
            L.append("  (non-finite = NaN, +inf and -inf; it includes the blank/NaN cells)")
            L.append("")
        if res.day_diffs:
            top = sorted(res.day_diffs.items(), key=lambda kv: kv[1], reverse=True)[:10]
            L.append("Days with most differing cells (top 10):")
            L += [f"  {d:<8} {n:,}" for d, n in top]
            L.append("")
        if res.samples:
            L.append(f"Sample differences (first {len(res.samples)}):")
            L.append(f"  {'item_id|store_id':<28}{'day':<9}{'validation':>12}{'evaluation':>12}")
            L += [f"  {k:<28}{d:<9}{a:>12}{b:>12}" for k, d, a, b in res.samples]
            L.append("")

    # ---- verdict ------------------------------------------------------------
    L.append(_section("Verdict"))
    if res.fatal:
        L.append(f"FATAL: {res.fatal}")
    L += [f"FAIL: {f}" for f in res.failures]
    if not ok and not res.fatal and not res.failures:
        L.append("FAIL: the run did not complete all checks.")
    if res.report_error:
        L.append(f"REPORT PROBLEM: {res.report_error}")
    if ok:
        L.append("All checks passed. Safe to proceed to Stage 4 (Sales ETL).")
    else:
        L.append("Reconciliation did NOT pass. Do not start Sales ETL.")
    L.append(BAR)
    return "\n".join(L) + "\n"


def render_minimal_report(res: Result, render_exc: Exception) -> str:
    """Last-resort report used only if render_report() itself raised.

    Keeps the ORIGINAL fatal error and failures visible and never claims success.
    """
    L = [
        BAR,
        "CART SALES RECONCILIATION REPORT  (Stage 2) - MINIMAL",
        BAR,
        "RESULT          : NOT CONFIRMED (the full report could not be rendered)",
        f"Report problem  : {type(render_exc).__name__}: {render_exc}",
        "",
    ]
    if res.fatal:
        L.append(f"FATAL: {res.fatal}")
    L += [f"FAIL: {f}" for f in res.failures]
    if not res.fatal and not res.failures:
        L.append("No failures were recorded, but the result is not confirmed. Re-run the stage.")
    L += ["Do not start Sales ETL until a full report confirms success.", BAR]
    return "\n".join(L) + "\n"


def write_report(res: Result) -> None:
    """Write the report atomically (temp file, then replace)."""
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    try:
        text = render_report(res)
    except Exception as exc:  # noqa: BLE001 - never let a reporting bug hide the real result
        res.report_error = f"report rendering failed: {type(exc).__name__}: {exc}"
        traceback.print_exc()
        text = render_minimal_report(res, exc)
    try:
        REPORT_TMP_PATH.write_text(text, encoding="utf-8")
        os.replace(REPORT_TMP_PATH, REPORT_PATH)
    except OSError:
        try:
            REPORT_TMP_PATH.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def remove_stale_report() -> None:
    """Delete a report from a previous run so it cannot be mistaken for this run's result."""
    for path in (REPORT_PATH, REPORT_TMP_PATH):
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            print(f"WARNING: could not remove previous report {path}: {exc}", file=sys.stderr)


# --------------------------------------------------------------------------
# Orchestration
# --------------------------------------------------------------------------
def run(res: Result) -> None:
    print("[1/5] Checking source files ...")
    check_file_exists(VALID_LABEL, SALES_VALID_CSV, res)
    check_file_exists(EVAL_LABEL, SALES_EVAL_CSV, res)

    print("[2/5] Validating headers ...")
    valid_days = validate_header(VALID_LABEL, SALES_VALID_CSV, EXPECTED_VALID_DAYS, res)
    validate_header(EVAL_LABEL, SALES_EVAL_CSV, EXPECTED_EVAL_DAYS, res)  # d_1..d_1941

    print("[3/5] Loading keys (item_id, store_id only) ...")
    res.keysets[VALID_LABEL] = load_keys(VALID_LABEL, SALES_VALID_CSV)
    res.keysets[EVAL_LABEL] = load_keys(EVAL_LABEL, SALES_EVAL_CSV)

    print("[4/5] Reconciling keys ...")
    common, pos_v, pos_e = reconcile_keys(res)
    print(f"      matched {res.matched:,} | missing {len(res.missing_in_eval):,} | "
          f"extra {len(res.extra_in_eval):,}")

    print(f"[5/5] Comparing d_1..d_{EXPECTED_VALID_DAYS} in batches of {BATCH_DAYS} columns ...")
    if res.matched:
        compare_values(valid_days, common, pos_v, pos_e, res)

    evaluate_failures(res)
    res.completed = True


def main() -> int:
    for stream in (sys.stdout, sys.stderr):      # never crash on an unprintable character
        try:
            stream.reconfigure(errors="replace")
        except Exception:  # noqa: BLE001
            pass

    t0 = time.perf_counter()
    res = Result(started=datetime.now())
    remove_stale_report()
    code = 0
    try:
        run(res)
    except EtlError as exc:
        res.fatal = f"{type(exc).__name__}: {exc}"
        code = 1
    except KeyboardInterrupt:
        res.fatal = "Interrupted by user"
        code = 2
    except Exception as exc:  # noqa: BLE001 - report then exit 2
        res.fatal = f"Unexpected {type(exc).__name__}: {exc}"
        traceback.print_exc()
        code = 2

    res.elapsed = time.perf_counter() - t0
    if code == 0:
        if res.failures:
            code = 1
        elif not res.completed:                       # defensive: should be unreachable
            res.fatal = "the run ended without completing all checks"
            code = 2

    report_written = False
    try:
        write_report(res)
        report_written = True
    except Exception as exc:  # noqa: BLE001
        res.report_error = f"could not write {REPORT_PATH}: {type(exc).__name__}: {exc}"
    if report_written:
        print(f"\nReport written: {REPORT_PATH}")
    if res.report_error:
        print(f"\nREPORT PROBLEM: {res.report_error}", file=sys.stderr)
        code = code or 2

    if code == 0:
        print("RESULT: PASSED - validation and evaluation agree on all compared cells.")
    else:
        print(f"RESULT: FAILED (exit code {code})")
        if res.fatal:
            print(f"  {res.fatal}")
        for f in res.failures:
            print(f"  - {f}")
    return code


if __name__ == "__main__":
    sys.exit(main())
