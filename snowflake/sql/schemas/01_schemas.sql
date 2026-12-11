-- Layered schemas. Data only flows RAW -> STAGING -> ANALYTICS.
USE ROLE SYSADMIN;

CREATE SCHEMA IF NOT EXISTS {{DB}}.RAW
    COMMENT = 'Landing zone: append-only copy of what the pipeline extracted (flattened, not cleaned)';
CREATE SCHEMA IF NOT EXISTS {{DB}}.STAGING
    COMMENT = 'Cleaned, validated, de-duplicated current state of each source entity';
CREATE SCHEMA IF NOT EXISTS {{DB}}.ANALYTICS
    COMMENT = 'Dimensional model (facts + dimensions) and views. The ONLY schema the API and Power BI can read';
CREATE SCHEMA IF NOT EXISTS {{DB}}.CONTROL
    COMMENT = 'Pipeline bookkeeping: watermarks, run history, data-quality results';
