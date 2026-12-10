-- One small warehouse per workload so costs are attributable and one
-- workload cannot starve another. All start suspended and auto-suspend after 60s.
-- XSMALL is the smallest size; resize only if queries are measurably slow.
USE ROLE SYSADMIN;

CREATE WAREHOUSE IF NOT EXISTS GEARSWAP_PIPELINE_WH WITH
    WAREHOUSE_SIZE = 'XSMALL' AUTO_SUSPEND = 60 AUTO_RESUME = TRUE INITIALLY_SUSPENDED = TRUE
    STATEMENT_TIMEOUT_IN_SECONDS = 3600
    COMMENT = 'Data pipeline loads and transforms';

CREATE WAREHOUSE IF NOT EXISTS GEARSWAP_API_WH WITH
    WAREHOUSE_SIZE = 'XSMALL' AUTO_SUSPEND = 60 AUTO_RESUME = TRUE INITIALLY_SUSPENDED = TRUE
    STATEMENT_TIMEOUT_IN_SECONDS = 120
    COMMENT = 'FastAPI analytics endpoints (short, read-only queries)';

CREATE WAREHOUSE IF NOT EXISTS GEARSWAP_BI_WH WITH
    WAREHOUSE_SIZE = 'XSMALL' AUTO_SUSPEND = 60 AUTO_RESUME = TRUE INITIALLY_SUSPENDED = TRUE
    STATEMENT_TIMEOUT_IN_SECONDS = 600
    COMMENT = 'Power BI refresh and DirectQuery';
