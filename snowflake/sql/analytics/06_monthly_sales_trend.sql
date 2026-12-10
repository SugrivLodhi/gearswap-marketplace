-- BUSINESS QUESTION: "How are monthly sales trending, and how does each month compare with the
-- previous month and the same month last year?"
-- Net revenue, orders and average order value per month, with month-over-month and year-over-year
-- growth and a 3-month rolling average. A calendar spine of months keeps LAG() honest: a month with
-- no sales appears as 0 instead of making LAG(1) skip back two months.
-- IS_PARTIAL_MONTH marks the latest month when data stops before month end; don't read its growth as a decline.
-- Uses: CTEs, LAG window functions, a rolling-frame AVG.
USE ROLE SYSADMIN;
USE SCHEMA {{DB}}.ANALYTICS;

CREATE OR REPLACE VIEW V_MONTHLY_SALES_TREND AS
WITH monthly AS (
    SELECT MONTH_START_DATE,
           COUNT(*)                   AS ORDERS_PLACED,
           COUNT_IF(IS_REVENUE_ORDER) AS REVENUE_ORDERS,
           COUNT_IF(IS_CANCELLED)     AS CANCELLED_ORDERS,
           SUM(NET_REVENUE)           AS NET_REVENUE,
           SUM(GROSS_COLLECTED)       AS GROSS_COLLECTED
    FROM V_ORDERS GROUP BY MONTH_START_DATE
),
bounds AS (
    SELECT MIN(MONTH_START_DATE) AS FIRST_MONTH, MAX(MONTH_START_DATE) AS LAST_MONTH FROM monthly
),
last_day AS (
    SELECT MAX(ORDER_DATE) AS LAST_ORDER_DATE FROM V_ORDERS
),
spine AS (
    SELECT DISTINCT d.MONTH_START_DATE, d.YEAR_MONTH
    FROM DIM_DATE d JOIN bounds b ON d.FULL_DATE BETWEEN b.FIRST_MONTH AND b.LAST_MONTH
),
filled AS (
    SELECT s.MONTH_START_DATE, s.YEAR_MONTH,
           COALESCE(m.ORDERS_PLACED, 0)    AS ORDERS_PLACED,
           COALESCE(m.REVENUE_ORDERS, 0)   AS REVENUE_ORDERS,
           COALESCE(m.CANCELLED_ORDERS, 0) AS CANCELLED_ORDERS,
           COALESCE(m.NET_REVENUE, 0)      AS NET_REVENUE,
           COALESCE(m.GROSS_COLLECTED, 0)  AS GROSS_COLLECTED
    FROM spine s LEFT JOIN monthly m ON m.MONTH_START_DATE = s.MONTH_START_DATE
)
SELECT f.MONTH_START_DATE, f.YEAR_MONTH, f.ORDERS_PLACED, f.REVENUE_ORDERS, f.CANCELLED_ORDERS,
       f.NET_REVENUE, f.GROSS_COLLECTED,
       f.NET_REVENUE / NULLIF(f.REVENUE_ORDERS, 0) AS AVG_ORDER_VALUE_NET,
       (f.NET_REVENUE - LAG(f.NET_REVENUE, 1)  OVER (ORDER BY f.MONTH_START_DATE))
           / NULLIF(LAG(f.NET_REVENUE, 1)  OVER (ORDER BY f.MONTH_START_DATE), 0) AS NET_REVENUE_MOM_GROWTH,
       (f.NET_REVENUE - LAG(f.NET_REVENUE, 12) OVER (ORDER BY f.MONTH_START_DATE))
           / NULLIF(LAG(f.NET_REVENUE, 12) OVER (ORDER BY f.MONTH_START_DATE), 0) AS NET_REVENUE_YOY_GROWTH,
       AVG(f.NET_REVENUE) OVER (ORDER BY f.MONTH_START_DATE ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) AS NET_REVENUE_3M_AVG,
       (f.MONTH_START_DATE = DATE_TRUNC('month', l.LAST_ORDER_DATE)
        AND l.LAST_ORDER_DATE < LAST_DAY(l.LAST_ORDER_DATE)) AS IS_PARTIAL_MONTH
FROM filled f CROSS JOIN last_day l;
