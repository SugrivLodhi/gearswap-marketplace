-- BUSINESS QUESTION: "Which sellers are performing best, and who is growing or struggling?"
-- Per seller: lifetime revenue/orders/units, average order value, cancellation rate, revenue rank
-- and share, active listings, and revenue in the last 30 days vs the 30 days before (growth).
-- "Last 30 days" is measured back from the most recent order date in the data, not today's date, so
-- results are reproducible and don't collapse to zero if the pipeline is paused.
-- Uses: CTEs, conditional aggregation, RANK / RATIO_TO_REPORT window functions.
USE ROLE SYSADMIN;
USE SCHEMA {{DB}}.ANALYTICS;

CREATE OR REPLACE VIEW V_SELLER_PERFORMANCE AS
WITH as_of AS (
    SELECT MAX(ORDER_DATE) AS AS_OF_DATE FROM V_SALES_ITEMS
),
per_seller AS (
    SELECT i.SELLER_KEY, i.SELLER_NAME, i.SELLER_STATE,
           SUM(i.NET_REVENUE)                                       AS NET_REVENUE,
           SUM(IFF(i.IS_REVENUE_ORDER, i.QUANTITY, 0))              AS UNITS_SOLD,
           COUNT(DISTINCT i.ORDER_ID)                               AS ORDERS_RECEIVED,
           COUNT(DISTINCT IFF(i.IS_REVENUE_ORDER, i.ORDER_ID, NULL)) AS REVENUE_ORDERS,
           COUNT(DISTINCT IFF(i.IS_CANCELLED, i.ORDER_ID, NULL))    AS CANCELLED_ORDERS,
           SUM(IFF(i.ORDER_DATE >  DATEADD(day, -30, a.AS_OF_DATE), i.NET_REVENUE, 0)) AS REVENUE_LAST_30D,
           SUM(IFF(i.ORDER_DATE >  DATEADD(day, -60, a.AS_OF_DATE)
               AND i.ORDER_DATE <= DATEADD(day, -30, a.AS_OF_DATE), i.NET_REVENUE, 0)) AS REVENUE_PRIOR_30D
    FROM V_SALES_ITEMS i CROSS JOIN as_of a
    GROUP BY i.SELLER_KEY, i.SELLER_NAME, i.SELLER_STATE
),
listings AS (
    SELECT SELLER_KEY, COUNT(*) AS ACTIVE_PRODUCTS
    FROM DIM_PRODUCTS WHERE NOT IS_DELETED GROUP BY SELLER_KEY
)
SELECT p.SELLER_KEY, p.SELLER_NAME, p.SELLER_STATE,
       p.NET_REVENUE, p.UNITS_SOLD, p.ORDERS_RECEIVED, p.REVENUE_ORDERS, p.CANCELLED_ORDERS,
       p.NET_REVENUE / NULLIF(p.REVENUE_ORDERS, 0)       AS AVG_ORDER_VALUE_NET,
       p.CANCELLED_ORDERS / NULLIF(p.ORDERS_RECEIVED, 0) AS CANCELLATION_RATE,
       COALESCE(l.ACTIVE_PRODUCTS, 0)                    AS ACTIVE_PRODUCTS,
       RANK() OVER (ORDER BY p.NET_REVENUE DESC)         AS REVENUE_RANK,
       RATIO_TO_REPORT(p.NET_REVENUE) OVER ()            AS REVENUE_SHARE,
       p.REVENUE_LAST_30D, p.REVENUE_PRIOR_30D,
       (p.REVENUE_LAST_30D - p.REVENUE_PRIOR_30D) / NULLIF(p.REVENUE_PRIOR_30D, 0) AS REVENUE_GROWTH_30D
FROM per_seller p
LEFT JOIN listings l ON l.SELLER_KEY = p.SELLER_KEY;
