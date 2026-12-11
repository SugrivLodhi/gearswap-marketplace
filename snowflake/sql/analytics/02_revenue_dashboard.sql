-- BUSINESS QUESTION: "How much money did we actually collect each day, and is it trending up?"
-- Daily net revenue with a gap-free calendar, a 7-day moving average and a month-to-date running total.
-- Uses: a CTE chain, a calendar spine (so days with no sales show 0 instead of vanishing and the
-- moving average is over real days), and window functions (AVG OVER a 7-row frame, SUM OVER a month partition).
USE ROLE SYSADMIN;
USE SCHEMA {{DB}}.ANALYTICS;

CREATE OR REPLACE VIEW V_REVENUE_DAILY AS
WITH orders_daily AS (
    SELECT ORDER_DATE,
           COUNT(*)                          AS ORDERS_PLACED,
           COUNT_IF(IS_CANCELLED)            AS CANCELLED_ORDERS,
           COUNT_IF(IS_REVENUE_ORDER)        AS REVENUE_ORDERS,
           SUM(IFF(IS_REVENUE_ORDER, UNITS, 0)) AS UNITS_SOLD,
           SUM(NET_REVENUE)                  AS NET_REVENUE,
           SUM(GROSS_COLLECTED)              AS GROSS_COLLECTED,
           SUM(REFUNDED_AMOUNT)              AS REFUNDED_AMOUNT
    FROM V_ORDERS
    GROUP BY ORDER_DATE
),
bounds AS (
    SELECT MIN(ORDER_DATE) AS FIRST_DAY, MAX(ORDER_DATE) AS LAST_DAY FROM orders_daily
),
spine AS (
    SELECT d.FULL_DATE AS ORDER_DATE, d.MONTH_START_DATE
    FROM DIM_DATE d JOIN bounds b ON d.FULL_DATE BETWEEN b.FIRST_DAY AND b.LAST_DAY
),
daily AS (
    SELECT s.ORDER_DATE, s.MONTH_START_DATE,
           COALESCE(o.ORDERS_PLACED, 0)     AS ORDERS_PLACED,
           COALESCE(o.CANCELLED_ORDERS, 0)  AS CANCELLED_ORDERS,
           COALESCE(o.REVENUE_ORDERS, 0)    AS REVENUE_ORDERS,
           COALESCE(o.UNITS_SOLD, 0)        AS UNITS_SOLD,
           COALESCE(o.NET_REVENUE, 0)       AS NET_REVENUE,
           COALESCE(o.GROSS_COLLECTED, 0)   AS GROSS_COLLECTED,
           COALESCE(o.REFUNDED_AMOUNT, 0)   AS REFUNDED_AMOUNT
    FROM spine s LEFT JOIN orders_daily o ON o.ORDER_DATE = s.ORDER_DATE
)
SELECT ORDER_DATE, ORDERS_PLACED, CANCELLED_ORDERS, REVENUE_ORDERS, UNITS_SOLD,
       NET_REVENUE, GROSS_COLLECTED, REFUNDED_AMOUNT,
       NET_REVENUE / NULLIF(REVENUE_ORDERS, 0) AS AVG_ORDER_VALUE_NET,
       AVG(NET_REVENUE) OVER (ORDER BY ORDER_DATE ROWS BETWEEN 6 PRECEDING AND CURRENT ROW) AS NET_REVENUE_7D_AVG,
       SUM(NET_REVENUE) OVER (PARTITION BY MONTH_START_DATE ORDER BY ORDER_DATE) AS NET_REVENUE_MTD
FROM daily;
