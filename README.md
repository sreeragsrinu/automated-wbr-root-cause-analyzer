<div align="center">

# Automated WBR Reporting & Operations Root Cause Analyzer

![Project Banner](images/image1.png)

### Your metrics dropped. Why?
**Detect → Drill down → Investigate**

![Python](https://img.shields.io/badge/Python-ETL%20%26%20automation-3776AB?logo=python&logoColor=white)
![MySQL](https://img.shields.io/badge/MySQL-8.0.22%2B-4479A1?logo=mysql&logoColor=white)
![pandas](https://img.shields.io/badge/pandas-data%20processing-150458?logo=pandas&logoColor=white)
![Power BI](https://img.shields.io/badge/Power%20BI-3%20pages-F2C811)

| 59.2M daily sales records | 276 weeks compared | 28 significant declines | 294 investigation findings |
|:---:|:---:|:---:|:---:|

</div>

An end-to-end operations analytics project that automates Weekly Business Review (WBR) reporting, validates data integrity, identifies significant performance declines, and generates structured investigation findings.

![Project Overview Banner](images/image2.png)

---

## Table of Contents

[Overview](#overview) · [Business Problem](#business-problem) · [Key Features](#key-features) · [Architecture](#system-architecture) · [Data Pipeline](#data-pipeline) · [Database](#database-design) · [WBR](#wbr-analytics) · [RCA](#root-cause-analysis) · [Dashboard](#power-bi-dashboard) · [Results](#validation-and-results) · [Tech Stack](#technology-stack) · [Structure](#project-structure) · [Setup](#installation-and-setup) · [Running](#running-the-pipeline) · [Reports](#generated-reports) · [Decisions](#engineering-decisions) · [Limitations](#limitations) · [Roadmap](#roadmap)

---

## Overview

A decline in a weekly metric is only the start of the question. Teams also need to know which categories, stores and products are involved, how large the change is, whether it is widespread, and where to look first.

This project uses Python, MySQL and Power BI to turn raw historical sales data into validated analytical tables, weekly metrics, decline analysis and investigation-ready reports.

### Objectives

1. Automate data ingestion and transformation.
2. Validate data consistency and reconciliation.
3. Generate weekly business performance metrics.
4. Flag significant weekly declines (bottom 10% of historical week-over-week growth).
5. Identify contributing categories, stores and products.
6. Generate structured RCA reports.
7. Present operational insights through Power BI.

---

## Business Problem

An operations team sees that weekly sales volume has fallen 13%. The number alone does not say what to do next.

| Business question | Analytical approach |
|---|---|
| How much did performance decline? | Week-over-week comparison |
| Is the decline significant? | Historical decline threshold |
| Which categories contributed most? | Category contribution analysis |
| Which stores are affected? | Store contribution analysis |
| Which products are declining? | Product contribution analysis |
| Is the issue widespread? | Decline breadth |
| Where should the team investigate? | Ranked findings |

---

## Key Features

| Area | What it does |
|---|---|
| **Automated ETL** | Converts wide-format sales to a daily fact table in batches, loads MySQL, keeps an audit trail |
| **Data quality** | Checks schema, keys, row counts and source file agreement |
| **WBR reporting** | Weekly, store, product and category summaries with week-over-week change |
| **Root cause analysis** | Flags significant declines, ranks contributors, measures breadth |
| **Reporting** | CSV files, a Markdown summary and a Power BI dashboard |

---

## System Architecture

```mermaid
flowchart TD
    A["Raw M5 Dataset"] --> B["Data Validation"]
    B --> C["Python ETL Pipeline"]
    C --> D[("MySQL Database")]
    D --> E["Weekly Business Review"]
    E --> F["Operations Root Cause Analysis"]
    F --> G["RCA Report Generation"]
    G --> H["CSV Reports"]
    G --> I["Markdown Report"]
    H --> J["Power BI Dashboard"]
```

---

## Data Pipeline

```mermaid
flowchart TD
    A["Source CSV Files"] --> B["Configuration, Connection and Pre-flight Checks"]
    B --> C["Dimension ETL"]
    C --> D["Sales ETL"]
    D --> E["Price ETL"]
    E --> F["Audit and Data Checks"]
    F --> H["WBR Generation"]
    H --> I["RCA Analysis"]
    I --> J["Report Generation"]
```

Source reconciliation is run separately (`etl_reconciliation.py`). It compares the validation and evaluation sales files over their 1,913 shared days.

### Data Sources

Walmart historical sales from the [M5 Forecasting Accuracy competition](https://www.kaggle.com/competitions/m5-forecasting-accuracy).

| Source file | Description |
|---|---|
| `calendar.csv` | Dates, events and week identifiers |
| `sales_train_evaluation.csv` | Daily unit sales (source for `fact_sales`) |
| `sales_train_validation.csv` | Earlier sales file, used for reconciliation |
| `sell_prices.csv` | Weekly selling price by store and product |

| Dataset metric | Value |
|---|---:|
| Products | 3,049 |
| Stores | 10 |
| Daily sales records | 59,181,090 |
| Price records | 6,841,121 |
| Historical units | 66,927,173 |
| Calendar records | 1,969 |
| Calendar weeks | 282 |

The raw dataset is not included in this repository.

### ETL Engineering

- Wide-to-long transformation in 50-day batches, with row counts checked per day.
- Loading with `LOAD DATA LOCAL INFILE`, with warnings checked after each load.
- Audit status for each load (`STARTED`, `COMPLETED`, `FAILED`).
- Restart safety: loaded sales batches are verified before being skipped.
- Schema check against the live database, a run lock and pipeline logging.

---

## Database Design

| Group | Tables and views |
|---|---|
| Dimensions | `dim_week`, `dim_date`, `dim_store`, `dim_product` |
| Facts | `fact_sales`, `fact_prices` |
| Staging and audit | `stg_calendar`, `stg_item_store`, `stg_sales_long`, `stg_sell_prices`, `etl_load_audit` |
| WBR | `wbr_weekly_summary`, `wbr_store_summary`, `wbr_product_summary`, `wbr_category_summary` |
| RCA | `rca_config`, `rca_weekly_analysis`, `rca_weekly_summary`, `rca_investigation_findings` |
| RCA detail | `rca_category_contribution`, `rca_store_contribution`, `rca_product_contribution`, `rca_category_breadth`, `rca_store_breadth`, `rca_product_breadth` |
| Views | `vw_week_calendar`, `vw_weekly_store_category`, `vw_weekly_item_store_price_sales`, `v_rca_investigation_summary` |

```mermaid
erDiagram
    dim_week ||--o{ dim_date : contains
    dim_date ||--o{ fact_sales : date_key
    dim_store ||--o{ fact_sales : store_key
    dim_product ||--o{ fact_sales : product_key
    dim_store ||--o{ fact_prices : store_key
    dim_product ||--o{ fact_prices : product_key
    dim_week ||--o{ fact_prices : wm_yr_wk
```

---

## WBR Analytics

| WBR view | Purpose |
|---|---|
| Weekly Summary | Overall weekly performance |
| Store Summary | Performance by store |
| Product Summary | Performance by product |
| Category Summary | Performance by category |

Weeks follow the retail week identifier `wm_yr_wk` (Saturday to Friday). Week-over-week change is calculated only between adjacent, complete weeks.

- **Absolute change:** `Current units - Previous units`
- **Percentage change:** `((Current - Previous) / Previous) × 100`
- **Estimated sales value:** `Units sold × weekly selling price`

---

## Root Cause Analysis

```mermaid
flowchart TD
    A["Weekly WBR Metrics"] --> B["Compare Comparable Weeks"]
    B --> C["Calculate Week-over-Week Changes"]
    C --> G["Category, Store and Product Contributions"]
    G --> J["Decline Breadth"]
    J --> D["Apply Historical Decline Threshold"]
    D --> E{"Significant Decline?"}
    E -- No --> F["Retain for Monitoring"]
    E -- Yes --> K["Findings: top 3 categories, top 3 stores, top 5 products"]
    K --> L["RCA Reports"]
```

- **Threshold:** SQL `NTILE(10)` groups weekly growth rates; the bottom decile marks unusually weak weeks. This is a historical screening method, not a test of statistical significance.
- **Contribution:** an entity's unit decline divided by the net weekly decline. Growth elsewhere can push the total of the shares above 100%.
- **Breadth:** the share of entities that declined, for example `1,986 / 3,049 = 65.14%` of products.

A contributing product, store or category is not automatically the cause. Establishing cause needs more operational data.

---

## Power BI Dashboard

### 1. Executive WBR
Key metrics, weekly trend, significant declines and contributing dimensions.

![Executive WBR Dashboard](images/1.png)

### 2. Decline Analysis
Category, store and product-level performance changes.

![Decline Analysis Dashboard](images/2.png)

### 3. Business Insights
Business interpretation of the example decline week.

![Business Insights Dashboard](images/3.png)

> **Note:** the Business Insights commentary is fixed text for week 11547. It does not change with slicer selections or new data.

---

## Validation and Results

| Source reconciliation | Result |
|---|---:|
| Item-store series checked | 30,490 |
| Cells compared | 58,327,370 |
| Missing / extra keys | 0 / 0 |
| Value differences | 0 |

| WBR output | Records | RCA metric | Result |
|---|---:|---|---:|
| Weekly summary | 278 | Comparable weeks | 276 |
| Store summary | 2,780 | Significant decline weeks | 28 |
| Product summary | 847,622 | Investigation findings | 294 |
| Category summary | 834 | Missing breadth / mismatches / duplicates | 0 / 0 / 0 |

### Latest Significant Decline: Week 11547 (19–25 December 2015)

| Metric | Result |
|---|---:|
| Previous week units | 269,093 |
| Current week units | 233,626 |
| Unit change | -35,467 |
| Percentage change | -13.18% |
| Estimated sales value change | -14.57% |
| Declining categories / stores | 3 of 3 / 10 of 10 |
| Declining products | 1,986 of 3,049 (65.14%) |
| FOODS share of net decline | 70.79% |

> **Lead to check:** this week contains Christmas Day, and all five Christmas weeks in the data are among the 28 significant declines. The RCA engine does not yet analyse calendar events, and this does not prove the cause.

---

## Technology Stack

| Technology | Usage |
|---|---|
| Python | ETL, automation, validation and reporting |
| pandas | Data processing |
| MySQL 8 / SQL | Storage, transformation, WBR and RCA |
| Power BI | Interactive dashboard |
| Git and GitHub | Version control and documentation |

---

## Project Structure

```text
automated-wbr-root-cause-analyzer/
├── database/
│   ├── cart_database_schema.sql
│   └── *.sql
├── documentation/
│   ├── business_requirements.md
│   └── etl_implementation_plan.md
├── images/                  # image1.png, image2.png, 1.jpg, 2.jpg, 3.jpg
├── reports/
│   ├── rca_weekly_analysis.csv
│   ├── rca_significant_declines.csv
│   ├── rca_investigation_findings.csv
│   └── latest_rca_report.md
├── src/data_pipeline/
│   ├── etl_config.py, etl_db.py, etl_schema_contract.py
│   ├── etl_dimensions.py, etl_sales.py, etl_prices.py
│   ├── etl_audit.py, etl_checks.py, etl_reconciliation.py
│   ├── run_etl.py, run_full_pipeline.py, run_rca_report.py
│   ├── sql_runner.py, test_db_connection.py
│   └── data_profiling.py, data_validation.py
├── .env.example
├── .gitignore
├── requirements-etl.txt
├── Automated_WBR_Operations_RCA.pbix
└── README.md
```

---

## Installation and Setup

**Prerequisites:** Python (developed on 3.14), MySQL Server 8.0.22+ with the `mysql` client on `PATH`, Power BI Desktop and Git.

> **Known limitation:** the script that creates and fills `wbr_store_summary` is not yet in this repository, so a clean installation will stop at the RCA stage.

```powershell
git clone https://github.com/sreeragsrinu/automated-wbr-root-cause-analyzer.git
cd automated-wbr-root-cause-analyzer
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-etl.txt
pip install "mysql-connector-python>=9.2"
```

Prepare the database. Each `-p` asks for the password securely.

```powershell
mysql -u root -p -e "CREATE DATABASE IF NOT EXISTS cart_operations_analytics;"
mysql -u root -p cart_operations_analytics -e "SOURCE database/cart_database_schema.sql"
mysql -u root -p cart_operations_analytics -e "SOURCE database/create_wbr_weekly_summary.sql"
mysql -u root -p -e "SET GLOBAL local_infile = 1;"
Copy-Item .env.example .env
```

Leave the password out of `.env` to be prompted for it, and never commit `.env`. Place the four M5 CSV files in `data/raw/`.

---

## Running the Pipeline

Run from the repository root.

```powershell
# Optional: reconcile the source sales files
python src\data_pipeline\etl_reconciliation.py

# Full rebuild
python src\data_pipeline\run_full_pipeline.py --mode full-rebuild

# Refresh RCA and reports from existing WBR tables
python src\data_pipeline\run_full_pipeline.py --mode refresh

# Detailed logging: DEBUG, INFO, WARNING or ERROR
python src\data_pipeline\run_full_pipeline.py --mode refresh --log-level DEBUG
```

A full rebuild does not rebuild store WBR, and it skips sales batches already loaded and verified. Logs are written to `logs/`. Exit codes: `0` success, `1` check failed, `2` database or unexpected error.

---

## Generated Reports

| Report | Description |
|---|---|
| `rca_weekly_analysis.csv` | Weekly performance analysis |
| `rca_significant_declines.csv` | Significant decline weeks |
| `rca_investigation_findings.csv` | Category, store and product findings |
| `latest_rca_report.md` | Latest RCA summary |

To refresh Power BI, run the pipeline, open the `.pbix`, check the data source paths point to your `reports/` folder, and select **Refresh**.

---

## Engineering Decisions

| Decision | Reason |
|---|---|
| ETL separate from orchestration | One stage can be rerun alone |
| Refresh and full-rebuild modes | RCA changes should not require reprocessing source data |
| Reconcile the source files | Wrong source data makes every later report wrong |
| WBR at several levels | Each level answers a different question |
| Contribution and breadth together | Concentrated and widespread declines need different investigations |
| RCA refresh in one transaction | A failed validation keeps the previous results |
| No causal claims | Sales data shows where change happened, not why |

---

## Limitations

The data does not include inventory or stockouts, customer behaviour, promotion or marketing activity, delivery performance, returns, cancellations, costs, margins or confirmed incidents.

Estimated sales value is not audited revenue or profit. The RCA engine identifies investigation areas and does not prove causality. The project is built for the M5 data structure.

---

## Roadmap

| Stage | Scope | Status |
|---|---|---|
| Version 1 | ETL, WBR, RCA, reports, Power BI, orchestration | Built; store WBR script still to be added |
| Version 2 | Upload interface for the four M5 files, validation, safe replacement, pipeline run, report download | In development, not in this repository |
| Version 3 | Other retail datasets, schema mapping, configurable metrics | Planned |

Further ideas: dynamic Power BI commentary, anomaly detection, scheduled WBR generation and more operational dimensions.

---

## Author

**Sreerag**

BCA Data Science Graduate | Data Analytics | Business Intelligence | Operations Analytics

GitHub: [@sreeragsrinu](https://github.com/sreeragsrinu)
LinkedIn: https://www.linkedin.com/in/sreerag-s-9b25162a7/
---

## Acknowledgements

Dataset: M5 Forecasting Accuracy competition, hosted on Kaggle. This is an independent portfolio project.

