-- CONTROL: pipeline bookkeeping. Lives in its own schema so the API role can read run
-- history without getting access to RAW/STAGING.
USE ROLE SYSADMIN;
USE SCHEMA {{DB}}.CONTROL;

-- High-water mark per entity: the largest source UPDATED_AT fully loaded so far.
-- Incremental runs extract WHERE updatedAt > LAST_UPDATED_AT (minus a small overlap).
CREATE TABLE IF NOT EXISTS PIPELINE_WATERMARKS (
    ENTITY             VARCHAR(50)   NOT NULL,   -- users | products | orders | payments
    LAST_UPDATED_AT    TIMESTAMP_NTZ NOT NULL,
    LAST_RUN_ID        VARCHAR(64),
    UPDATED_AT         TIMESTAMP_NTZ NOT NULL DEFAULT SYSDATE(),
    CONSTRAINT PK_PIPELINE_WATERMARKS PRIMARY KEY (ENTITY)
);

-- One row per pipeline run; powers GET /admin/pipeline/runs.
CREATE TABLE IF NOT EXISTS PIPELINE_RUNS (
    RUN_ID           VARCHAR(64)   NOT NULL,
    MODE             VARCHAR(20)   NOT NULL,     -- FULL | INCREMENTAL
    TRIGGERED_BY     VARCHAR(100),               -- cli | schedule | api:<admin id>
    STATUS           VARCHAR(20)   NOT NULL,     -- RUNNING | SUCCESS | FAILED
    STARTED_AT       TIMESTAMP_NTZ NOT NULL,
    FINISHED_AT      TIMESTAMP_NTZ,
    ROWS_BY_ENTITY   VARIANT,                    -- e.g. {"orders": {"extracted": 120, "merged": 120}}
    ERROR_MESSAGE    VARCHAR(4000),
    CONSTRAINT PK_PIPELINE_RUNS PRIMARY KEY (RUN_ID)
);

-- Results of the data-quality checks (source vs. destination counts, duplicates, nulls).
CREATE TABLE IF NOT EXISTS DATA_QUALITY_RESULTS (
    RUN_ID        VARCHAR(64)   NOT NULL,
    CHECK_NAME    VARCHAR(100)  NOT NULL,
    ENTITY        VARCHAR(50),
    SOURCE_COUNT  NUMBER(18,0),
    TARGET_COUNT  NUMBER(18,0),
    PASSED        BOOLEAN       NOT NULL,
    DETAILS       VARIANT,
    CHECKED_AT    TIMESTAMP_NTZ NOT NULL DEFAULT SYSDATE()
);
