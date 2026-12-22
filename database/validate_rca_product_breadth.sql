SELECT
    COUNT(*) AS total_weeks,
    SUM(total_products) AS product_records,
    SUM(net_units_change) AS cumulative_net_change,
    SUM(declining_products) AS declining_product_count,
    SUM(growing_products) AS growing_product_count
FROM rca_product_breadth;

SELECT *
FROM rca_product_breadth
WHERE wm_yr_wk = 11503;
