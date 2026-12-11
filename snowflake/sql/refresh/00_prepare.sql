-- Runs by the pipeline after every load (NOT by setup.py). Bind parameter: %(run_id)s only.
--
-- Which orders need their facts rebuilt? Any order whose header, lines or payments were written
-- to STAGING during THIS run (STAGING rows are stamped with _LOADED_AT when merged, and the run's
-- start time is recorded in CONTROL.PIPELINE_RUNS). A --full run touches every row, so it
-- rebuilds everything: run one after first deploying the dimensional model.
-- This is DDL, so it runs before (outside) the refresh transaction.
CREATE OR REPLACE TEMPORARY TABLE {{DB}}.STAGING.TMP_AFFECTED_ORDERS AS
SELECT ORDER_ID FROM {{DB}}.STAGING.STG_ORDERS
WHERE _LOADED_AT >= (SELECT STARTED_AT FROM {{DB}}.CONTROL.PIPELINE_RUNS WHERE RUN_ID = %(run_id)s)
UNION
SELECT ORDER_ID FROM {{DB}}.STAGING.STG_ORDER_ITEMS
WHERE _LOADED_AT >= (SELECT STARTED_AT FROM {{DB}}.CONTROL.PIPELINE_RUNS WHERE RUN_ID = %(run_id)s)
UNION
SELECT ORDER_ID FROM {{DB}}.STAGING.STG_PAYMENTS
WHERE _LOADED_AT >= (SELECT STARTED_AT FROM {{DB}}.CONTROL.PIPELINE_RUNS WHERE RUN_ID = %(run_id)s);
