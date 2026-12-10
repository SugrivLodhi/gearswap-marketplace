-- BUSINESS QUESTION: "Which SKUs are about to run out, and how much should be reordered?"
-- Demand = units ordered in non-cancelled orders (a customer wanted it, whether or not payment has
-- cleared yet), measured over the last 30 days back from the latest order date; if a SKU had no sales
-- in 30 days but some in 90, the 90-day rate is used so slow movers are not mistaken for dead stock.
-- DAYS_OF_COVER = stock / daily demand. STOCKOUT_RISK buckets: STOCKED_OUT (0 left, still selling),
-- CRITICAL (<7 days), HIGH (<14), MEDIUM (<30), LOW, NO_RECENT_DEMAND.
-- SUGGESTED_REORDER_UNITS tops stock up to 30 days of demand.
-- Deleted products are excluded. Uses: CTEs, conditional aggregation, RANK window function.
USE ROLE SYSADMIN;
USE SCHEMA {{DB}}.ANALYTICS;

CREATE OR REPLACE VIEW V_INVENTORY_DEMAND AS
WITH as_of AS (
    SELECT MAX(ORDER_DATE) AS AS_OF_DATE FROM V_ORDERS
),
demand AS (
    SELECT i.VARIANT_KEY,
           SUM(IFF(d.FULL_DATE > DATEADD(day, -30, a.AS_OF_DATE), i.QUANTITY, 0)) AS UNITS_LAST_30D,
           SUM(IFF(d.FULL_DATE > DATEADD(day, -90, a.AS_OF_DATE), i.QUANTITY, 0)) AS UNITS_LAST_90D
    FROM FACT_ORDER_ITEMS i
    JOIN DIM_DATE d ON d.DATE_KEY = i.ORDER_DATE_KEY
    CROSS JOIN as_of a
    WHERE NOT i.IS_CANCELLED
    GROUP BY i.VARIANT_KEY
),
sku AS (
    SELECT v.VARIANT_KEY, v.SKU, p.PRODUCT_KEY, p.NAME AS PRODUCT_NAME, p.CATEGORY, s.SELLER_KEY, s.SELLER_NAME,
           v.CURRENT_STOCK, COALESCE(dm.UNITS_LAST_30D, 0) AS UNITS_LAST_30D, COALESCE(dm.UNITS_LAST_90D, 0) AS UNITS_LAST_90D
    FROM DIM_PRODUCT_VARIANTS v
    JOIN DIM_PRODUCTS p ON p.PRODUCT_KEY = v.PRODUCT_KEY
    JOIN DIM_SELLERS s  ON s.SELLER_KEY  = p.SELLER_KEY
    LEFT JOIN demand dm ON dm.VARIANT_KEY = v.VARIANT_KEY
    WHERE v.VARIANT_KEY <> -1 AND NOT p.IS_DELETED
),
rated AS (
    SELECT *, IFF(UNITS_LAST_30D > 0, UNITS_LAST_30D / 30.0, UNITS_LAST_90D / 90.0) AS DAILY_DEMAND
    FROM sku
),
scored AS (
    SELECT *, IFF(DAILY_DEMAND > 0, CURRENT_STOCK / DAILY_DEMAND, NULL) AS DAYS_OF_COVER
    FROM rated
)
SELECT VARIANT_KEY, SKU, PRODUCT_KEY, PRODUCT_NAME, CATEGORY, SELLER_KEY, SELLER_NAME,
       CURRENT_STOCK, UNITS_LAST_30D, UNITS_LAST_90D, DAILY_DEMAND, DAYS_OF_COVER,
       CASE WHEN DAILY_DEMAND = 0            THEN 'NO_RECENT_DEMAND'
            WHEN CURRENT_STOCK = 0           THEN 'STOCKED_OUT'
            WHEN DAYS_OF_COVER < 7           THEN 'CRITICAL'
            WHEN DAYS_OF_COVER < 14          THEN 'HIGH'
            WHEN DAYS_OF_COVER < 30          THEN 'MEDIUM'
            ELSE 'LOW' END AS STOCKOUT_RISK,
       GREATEST(CEIL(DAILY_DEMAND * 30 - CURRENT_STOCK), 0) AS SUGGESTED_REORDER_UNITS,
       RANK() OVER (PARTITION BY CATEGORY ORDER BY DAYS_OF_COVER ASC NULLS LAST) AS COVER_RANK_IN_CATEGORY
FROM scored;
