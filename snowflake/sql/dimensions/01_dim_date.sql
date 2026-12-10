-- DIM_DATE: one row per calendar day, 2020-01-01 .. 2039-12-31. Filled once; re-running adds nothing.
-- Why a date dimension: every report slices by day/month/quarter/fiscal year. Precomputing those
-- attributes once means no query has to re-derive them, and Power BI gets a ready-made calendar.
-- DATE_KEY is the readable integer yyyymmdd, so it can be eyeballed and range-filtered.
USE ROLE SYSADMIN;
USE SCHEMA {{DB}}.ANALYTICS;

CREATE TABLE IF NOT EXISTS DIM_DATE (
    DATE_KEY          NUMBER(8,0)  NOT NULL,
    FULL_DATE         DATE         NOT NULL,
    YEAR              NUMBER(4,0)  NOT NULL,
    QUARTER           NUMBER(1,0)  NOT NULL,
    MONTH             NUMBER(2,0)  NOT NULL,
    MONTH_NAME        VARCHAR(3)   NOT NULL,   -- Jan, Feb, ...
    YEAR_MONTH        VARCHAR(7)   NOT NULL,   -- 2026-03
    MONTH_START_DATE  DATE         NOT NULL,
    WEEK_START_DATE   DATE         NOT NULL,   -- the Monday of that week
    DAY_OF_MONTH      NUMBER(2,0)  NOT NULL,
    DAY_OF_WEEK       NUMBER(1,0)  NOT NULL,   -- 1 = Monday .. 7 = Sunday
    DAY_NAME          VARCHAR(3)   NOT NULL,
    IS_WEEKEND        BOOLEAN      NOT NULL,
    FISCAL_YEAR       NUMBER(4,0)  NOT NULL,   -- Indian FY: April-March, named for the year it ends (FY2026 = Apr 2025 - Mar 2026)
    FISCAL_QUARTER    NUMBER(1,0)  NOT NULL,   -- Q1 = Apr-Jun
    CONSTRAINT PK_DIM_DATE PRIMARY KEY (DATE_KEY)
);

INSERT INTO DIM_DATE
SELECT
    YEAR(d) * 10000 + MONTH(d) * 100 + DAY(d),
    d,
    YEAR(d),
    QUARTER(d),
    MONTH(d),
    MONTHNAME(d),
    TO_CHAR(d, 'YYYY-MM'),
    DATE_TRUNC('month', d),
    DATEADD(day, 1 - DAYOFWEEKISO(d), d),
    DAY(d),
    DAYOFWEEKISO(d),
    DAYNAME(d),
    DAYOFWEEKISO(d) >= 6,
    YEAR(d) + IFF(MONTH(d) >= 4, 1, 0),
    CEIL(((MONTH(d) + 8) % 12 + 1) / 3)
FROM (
    SELECT DATEADD(day, ROW_NUMBER() OVER (ORDER BY SEQ4()) - 1, '2020-01-01'::DATE) AS d
    FROM TABLE(GENERATOR(ROWCOUNT => 7305))
)
WHERE NOT EXISTS (SELECT 1 FROM DIM_DATE);
