-- Read-only user for Power BI. Power BI's Snowflake connector signs in with a
-- username + password, so this is the one user that has a password.
-- Restrict it with a network policy if your account has one (see snowflake/README.md).
USE ROLE SECURITYADMIN;

CREATE USER IF NOT EXISTS GEARSWAP_BI_USER
    PASSWORD = '{{BI_PASSWORD}}'
    MUST_CHANGE_PASSWORD = FALSE
    DEFAULT_ROLE = GEARSWAP_BI_ROLE
    DEFAULT_WAREHOUSE = GEARSWAP_BI_WH
    COMMENT = 'Read-only user for Power BI';
ALTER USER GEARSWAP_BI_USER SET
    PASSWORD = '{{BI_PASSWORD}}'
    MUST_CHANGE_PASSWORD = FALSE
    DEFAULT_ROLE = GEARSWAP_BI_ROLE
    DEFAULT_WAREHOUSE = GEARSWAP_BI_WH;
GRANT ROLE GEARSWAP_BI_ROLE TO USER GEARSWAP_BI_USER;
