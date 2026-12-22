# Automated WBR Reporting + Operations Root Cause Analyzer

**Project Type:** Business Intelligence / Operations Analytics  
**Version:** 1.0  
**Status:** Initial Development  
**Sample Business:** Cart (Fictional E-commerce Company)

## 1. Business Scenario

Cart is a fictional e-commerce company that processes customer orders across multiple regions.

Its operations involve order management, warehouse processing, shipping, delivery, cancellations and returns.

The Operations Management team currently relies on manual reports to monitor business performance. Analysts spend considerable time collecting data, calculating KPIs, validating reports and investigating operational performance changes.

Management needs a centralised analytics solution that automates weekly reporting, improves data accuracy and helps identify the factors contributing to operational performance changes.

### Business Problem

The organisation faces five potential reporting and analytical challenges:

1. Manual preparation of weekly business reports.
2. Inconsistent KPI calculations across reports.
3. Data quality issues affecting reporting accuracy.
4. Difficulty identifying operational performance deviations.
5. Time-consuming investigations into performance changes.

These are simulated business challenges, not verified problems at Amazon.

## 2. Project Objectives

- Automate Weekly Business Review (WBR) reporting.
- Establish standardised operational KPI definitions.
- Implement automated data quality checks.
- Compare weekly, monthly and historical performance.
- Detect unusual KPI movements and operational deviations.
- Investigate contributing factors using SQL and Python.
- Present operational insights through Power BI.
- Generate actionable business recommendations.

## 3. Initial Business KPIs

| Category | KPI | Definition |
|---|---|---|
| Orders | Total Orders | Total number of orders received |
| Revenue | Total Revenue | Revenue generated from orders |
| Delivery | On-Time Delivery Rate | Percentage of delivered orders meeting promised delivery dates |
| Delivery | Average Delivery Time | Average time between order placement and delivery |
| Cancellation | Cancellation Rate | Percentage of orders cancelled |
| Returns | Return Rate | Percentage of delivered orders subsequently returned |
| Processing | Average Processing Time | Average time between order placement and dispatch |

## 4. Functional Requirements

- **FR-01: Data Ingestion** – Load operational datasets from CSV files.
- **FR-02: Data Processing** – Clean and transform raw data.
- **FR-03: Database Management** – Store processed data in MySQL.
- **FR-04: KPI Calculation** – Calculate operational KPIs using SQL.
- **FR-05: WBR Automation** – Generate weekly reports and comparisons.
- **FR-06: Data Quality Validation** – Detect missing values, duplicates, invalid dates and inconsistent records.
- **FR-07: Performance Monitoring** – Identify significant changes in operational KPIs.
- **FR-08: Root Cause Analysis** – Investigate performance by region, product category, delivery method, order status and reporting period.
- **FR-09: Dashboard Development** – Present findings through Power BI.
- **FR-10: Report Export** – Support Excel and CSV exports.

## 5. Non-Functional Requirements

| Requirement | Description |
|---|---|
| Accuracy | KPI calculations must follow documented definitions |
| Reliability | Reporting should produce consistent results |
| Scalability | Architecture should support additional datasets |
| Maintainability | SQL queries and Python modules should be organised |
| Reusability | Business rules should be configurable |
| Transparency | Root cause findings should include supporting evidence |
| Documentation | Data models, KPI definitions and workflows must be documented |

## 6. Technology Stack

| Technology | Purpose |
|---|---|
| Python | Data processing and automation |
| Pandas | Data cleaning and transformation |
| MySQL | Relational database |
| SQL | KPI calculations and analytical queries |
| Power BI | Reporting and visualisation |
| Excel | Report exports |
| Git & GitHub | Version control and documentation |

## 7. Expected System Outputs

### Output A: Weekly Business Review
- Weekly KPI summary.
- Week-over-week comparisons.
- Performance trends.
- KPI alerts.
- Operational performance breakdown.

### Output B: Root Cause Analysis
- Identification of affected operational segments.
- Contribution analysis.
- Historical performance comparisons.
- Evidence-based investigation findings.
- Recommended corrective actions.

### Output C: Data Quality Report
- Missing records.
- Duplicate records.
- Invalid data.
- Validation failures.
- Data quality summary.

## 8. Project Scope

**Included:**
- Operational data ingestion.
- Data cleaning and transformation.
- Relational database design.
- SQL analytical framework.
- Automated WBR reporting.
- Data quality validation.
- Root cause investigation.
- Power BI dashboard.

**Initially excluded:**
- Live integration with Amazon systems.
- Real-time operational monitoring.
- Production cloud deployment.
- Machine learning-based predictive modelling.

These may be considered future enhancements.

## 9. Assumptions and Limitations

- Cart is a fictional organisation.
- Initial operational data will come from publicly available or appropriately simulated datasets.
- Initial KPIs are proposed business metrics, not confirmed Amazon ROW AOP metrics.
- Root cause findings will identify evidence-supported contributing factors, not automatically claim causation.
- The framework will accommodate future changes in operational domains.

## 10. Success Criteria

The project will be considered successful when:

1. Raw operational data can be loaded and processed.
2. Validated data can be stored in MySQL.
3. Operational KPIs can be calculated consistently.
4. Weekly reports can be generated automatically.
5. Data quality issues can be detected and reported.
6. KPI deviations can be identified.
7. Root cause investigations can analyse performance by relevant dimensions.
8. Results can be visualised in Power BI.
9. The complete workflow is documented and reproducible.

---

**End of Business Requirements Document**