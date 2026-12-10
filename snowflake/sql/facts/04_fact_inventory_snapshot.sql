-- FACT_INVENTORY_SNAPSHOT. GRAIN: one row per variant per day (a "periodic snapshot").
-- MongoDB only stores today's stock, so history can only be built by recording it every day.
-- The pipeline overwrites today's row on each run, so the last run of the day wins.
-- History starts on the day the pipeline is first run; it cannot be back-filled.
USE ROLE SYSADMIN;
USE SCHEMA {{DB}}.ANALYTICS;

CREATE TABLE IF NOT EXISTS FACT_INVENTORY_SNAPSHOT (
    SNAPSHOT_DATE_KEY  NUMBER(8,0)   NOT NULL,
    VARIANT_KEY        NUMBER(38,0)  NOT NULL,
    PRODUCT_KEY        NUMBER(38,0)  NOT NULL,
    SELLER_KEY         NUMBER(38,0)  NOT NULL,
    STOCK              NUMBER(10,0),
    CONSTRAINT PK_FACT_INVENTORY_SNAPSHOT PRIMARY KEY (SNAPSHOT_DATE_KEY, VARIANT_KEY)
);
