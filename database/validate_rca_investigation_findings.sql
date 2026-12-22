SELECT
    finding_type,
    COUNT(*) AS total_findings,
    COUNT(DISTINCT wm_yr_wk) AS weeks_covered,
    MIN(contribution_rank) AS best_rank,
    MAX(contribution_rank) AS worst_rank
FROM rca_investigation_findings
GROUP BY finding_type
ORDER BY finding_type;

SELECT
    COUNT(*) AS total_findings,
    COUNT(DISTINCT CONCAT(wm_yr_wk, '-', finding_type, '-', entity_key)) AS unique_findings
FROM rca_investigation_findings;

SELECT *
FROM rca_investigation_findings
WHERE wm_yr_wk = 11503
ORDER BY finding_type, contribution_rank;
