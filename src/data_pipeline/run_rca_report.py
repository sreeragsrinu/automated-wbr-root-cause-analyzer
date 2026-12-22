from __future__ import annotations

import sys
import logging
from pathlib import Path

import pandas as pd


# --------------------------------------------------
# PROJECT CONFIGURATION
# --------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PIPELINE_DIR = Path(__file__).resolve().parent

sys.path.insert(0, str(PIPELINE_DIR))

from etl_config import load_db_settings
from etl_db import connect


REPORT_DIR = PROJECT_ROOT / "reports"
REPORT_DIR.mkdir(parents=True, exist_ok=True)


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

log = logging.getLogger("rca.report")


# --------------------------------------------------
# DATAFRAME EXTRACTION
# --------------------------------------------------

def fetch_dataframe(cursor, sql: str, params=()) -> pd.DataFrame:
    cursor.execute(sql, params)

    columns = [
        column[0]
        for column in cursor.description
    ]

    return pd.DataFrame(
        cursor.fetchall(),
        columns=columns
    )


# --------------------------------------------------
# MARKDOWN TABLE GENERATION
# --------------------------------------------------

def markdown_table(df: pd.DataFrame) -> str:

    if df.empty:
        return "No findings available."

    headers = list(df.columns)

    rows = [
        "| " + " | ".join(str(value) for value in headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |"
    ]

    for _, record in df.iterrows():

        values = []

        for value in record:

            if pd.isna(value):
                values.append("")

            elif isinstance(value, float):
                values.append(f"{value:,.2f}")

            else:
                values.append(str(value))

        rows.append(
            "| " + " | ".join(values) + " |"
        )

    return "\n".join(rows)


# --------------------------------------------------
# RCA REPORT GENERATION
# --------------------------------------------------

def generate_report(conn=None) -> None:

    owns_connection = conn is None

    if owns_connection:

        log.info("Connecting to MySQL...")

        settings = load_db_settings()
        conn = connect(settings)

    cursor = None

    try:

        cursor = conn.cursor()

        # ------------------------------------------
        # 1. WEEKLY RCA RESULTS
        # ------------------------------------------

        log.info("Retrieving weekly RCA results...")

        weekly = fetch_dataframe(
            cursor,
            """
            SELECT *
            FROM rca_weekly_summary
            ORDER BY wm_yr_wk
            """
        )

        # ------------------------------------------
        # 2. SIGNIFICANT DECLINE WEEKS
        # ------------------------------------------

        log.info("Retrieving significant decline weeks...")

        significant = weekly[
            weekly["analysis_status"] == "SIGNIFICANT_DECLINE"
        ].copy()

        significant = significant.sort_values(
            "wm_yr_wk",
            ascending=False
        )

        # ------------------------------------------
        # 3. INVESTIGATION FINDINGS
        # ------------------------------------------

        log.info("Retrieving ranked investigation findings...")

        findings = fetch_dataframe(
            cursor,
            """
            SELECT *
            FROM rca_investigation_findings
            ORDER BY
                wm_yr_wk,
                finding_type,
                contribution_rank
            """
        )

    finally:

        if cursor is not None:
            cursor.close()

        if owns_connection:
            conn.close()

    # --------------------------------------------------
    # 4. POWER BI CSV EXPORTS
    # --------------------------------------------------

    weekly.to_csv(
        REPORT_DIR / "rca_weekly_analysis.csv",
        index=False
    )

    significant.to_csv(
        REPORT_DIR / "rca_significant_declines.csv",
        index=False
    )

    findings.to_csv(
        REPORT_DIR / "rca_investigation_findings.csv",
        index=False
    )

    log.info("CSV exports completed.")

    # --------------------------------------------------
    # 5. LATEST RCA INVESTIGATION REPORT
    # --------------------------------------------------

    report_path = REPORT_DIR / "latest_rca_report.md"

    if significant.empty:

        report_text = (
            "# Operations Root Cause Investigation\n\n"
            "No significant decline weeks were detected in the current "
            "RCA results.\n"
        )

    else:

        latest = significant.iloc[0]

        week = int(latest["wm_yr_wk"])

        latest_findings = findings[
            findings["wm_yr_wk"] == week
        ].copy()

        categories = latest_findings[
            latest_findings["finding_type"] == "CATEGORY"
        ].sort_values("contribution_rank")

        stores = latest_findings[
            latest_findings["finding_type"] == "STORE"
        ].sort_values("contribution_rank")

        products = latest_findings[
            latest_findings["finding_type"] == "PRODUCT"
        ].sort_values("contribution_rank")

        report_text = f"""# Operations Root Cause Investigation

## 1. Weekly Performance

| Metric | Result |
|---|---:|
| Reporting week | {week} |
| Previous week | {int(latest['previous_wm_yr_wk'])} |
| Previous units | {int(latest['previous_units']):,} |
| Current units | {int(latest['current_units']):,} |
| Units change | {int(latest['units_change']):,} |
| Units growth | {float(latest['units_growth_pct']):.2f}% |
| Estimated sales value change | {float(latest['estimated_value_change']):,.2f} |
| Estimated value growth | {float(latest['estimated_value_growth_pct']):.2f}% |
| Analysis status | {latest['analysis_status']} |

## 2. Decline Concentration

| Dimension | Declining entities | Total entities | Declining percentage |
|---|---:|---:|---:|
| Categories | {int(latest['declining_categories'])} | {int(latest['total_categories'])} | {float(latest['declining_category_pct']):.2f}% |
| Stores | {int(latest['declining_stores'])} | {int(latest['total_stores'])} | {float(latest['declining_store_pct']):.2f}% |
| Products | {int(latest['declining_products'])} | {int(latest['total_products'])} | {float(latest['declining_product_pct']):.2f}% |

## 3. Leading Category Contributors

{markdown_table(categories[['entity_name', 'decline_units', 'contribution_pct', 'growth_pct', 'contribution_rank']])}

## 4. Leading Store Contributors

{markdown_table(stores[['entity_name', 'decline_units', 'contribution_pct', 'growth_pct', 'contribution_rank']])}

## 5. Leading Product Contributors

{markdown_table(products[['entity_name', 'decline_units', 'contribution_pct', 'growth_pct', 'contribution_rank']])}

## 6. Investigation Interpretation

The results identify the largest negative contributors and the breadth
of the observed performance decline.

These are investigation leads based on historical sales and price data.
They do not independently establish the underlying cause of the decline.

Inventory availability, supply constraints, promotions and other
operational causes cannot be confirmed from the available dataset.

Estimated sales value is calculated using available selling prices
and units sold. It should not be interpreted as audited revenue or profit.

## 7. Data Coverage

- Comparable weekly RCA records: {len(weekly):,}
- Significant decline weeks: {len(significant):,}
- Investigation finding records: {len(findings):,}

---
Generated automatically from the MySQL RCA analysis tables.
"""

    # --------------------------------------------------
    # 6. SAVE MARKDOWN REPORT
    # --------------------------------------------------

    report_path.write_text(
        report_text,
        encoding="utf-8"
    )

    # --------------------------------------------------
    # 7. COMPLETION SUMMARY
    # --------------------------------------------------

    log.info(
        "Investigation report generated: %s",
        report_path
    )

    log.info(
        "Weekly records exported: %s",
        len(weekly)
    )

    log.info(
        "Significant decline weeks: %s",
        len(significant)
    )

    log.info(
        "Investigation findings exported: %s",
        len(findings)
    )

    print("\nRCA REPORT GENERATION COMPLETED")

    print(f"Weekly records: {len(weekly)}")
    print(f"Significant decline weeks: {len(significant)}")
    print(f"Investigation findings: {len(findings)}")
    print(f"Output directory: {REPORT_DIR}")


# --------------------------------------------------
# STANDALONE EXECUTION
# --------------------------------------------------

if __name__ == "__main__":
    generate_report()