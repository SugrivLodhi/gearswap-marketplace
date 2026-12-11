-- BUSINESS QUESTION: "Do customers come back?"
-- V_CUSTOMER_RETENTION is a cohort table. A customer's COHORT is the month of their first paid order
-- (a revenue order). For each cohort and each later month we count how many of that cohort bought again,
-- and divide by the cohort's size. Row MONTHS_SINCE_FIRST = 0 is the cohort's first month (100%).
-- V_REPEAT_PURCHASE answers the simpler question: what share of customers ever bought twice?
-- Uses: CTEs, MIN() to find the first purchase, DATEDIFF for cohort age, a window COUNT for cohort size.
USE ROLE SYSADMIN;
USE SCHEMA {{DB}}.ANALYTICS;

CREATE OR REPLACE VIEW V_CUSTOMER_RETENTION AS
WITH paid AS (
    SELECT CUSTOMER_KEY, MONTH_START_DATE AS ACTIVITY_MONTH
    FROM V_ORDERS
    WHERE IS_REVENUE_ORDER AND CUSTOMER_KEY <> -1
    GROUP BY CUSTOMER_KEY, MONTH_START_DATE
),
cohorts AS (
    SELECT CUSTOMER_KEY, MIN(ACTIVITY_MONTH) AS COHORT_MONTH
    FROM paid GROUP BY CUSTOMER_KEY
),
cohort_sizes AS (
    SELECT COHORT_MONTH, COUNT(*) AS COHORT_SIZE FROM cohorts GROUP BY COHORT_MONTH
),
activity AS (
    SELECT c.COHORT_MONTH, DATEDIFF(month, c.COHORT_MONTH, p.ACTIVITY_MONTH) AS MONTHS_SINCE_FIRST,
           COUNT(DISTINCT p.CUSTOMER_KEY) AS ACTIVE_CUSTOMERS
    FROM paid p JOIN cohorts c ON c.CUSTOMER_KEY = p.CUSTOMER_KEY
    GROUP BY c.COHORT_MONTH, DATEDIFF(month, c.COHORT_MONTH, p.ACTIVITY_MONTH)
)
SELECT a.COHORT_MONTH, a.MONTHS_SINCE_FIRST, s.COHORT_SIZE, a.ACTIVE_CUSTOMERS,
       a.ACTIVE_CUSTOMERS / s.COHORT_SIZE AS RETENTION_RATE
FROM activity a JOIN cohort_sizes s ON s.COHORT_MONTH = a.COHORT_MONTH;

CREATE OR REPLACE VIEW V_REPEAT_PURCHASE AS
WITH per_customer AS (
    SELECT CUSTOMER_KEY, COUNT(*) AS PAID_ORDERS, SUM(NET_REVENUE) AS NET_REVENUE
    FROM V_ORDERS
    WHERE IS_REVENUE_ORDER AND CUSTOMER_KEY <> -1
    GROUP BY CUSTOMER_KEY
)
SELECT COUNT(*)                                      AS PAYING_CUSTOMERS,
       COUNT_IF(PAID_ORDERS >= 2)                    AS REPEAT_CUSTOMERS,
       COUNT_IF(PAID_ORDERS >= 2) / NULLIF(COUNT(*), 0) AS REPEAT_PURCHASE_RATE,
       AVG(PAID_ORDERS)                              AS AVG_ORDERS_PER_CUSTOMER,
       AVG(NET_REVENUE)                              AS AVG_NET_REVENUE_PER_CUSTOMER
FROM per_customer;
