# Go-live checklist

Nothing below has been done yet: no Snowflake account was available during the build.

1. [ ] Create a Snowflake account/user able to use ACCOUNTADMIN, SYSADMIN, SECURITYADMIN. Choose a monthly credit budget.
2. [ ] Generate two key pairs (pipeline, API). Run `snowflake/setup.py` (dry run first). Confirm every `verify/` query passes.
3. [ ] Run `python -m src.cli run --full --dry-run --out DIR`, inspect the CSVs, then `run --full` for real.
4. [ ] Check the run's `CONTROL.DATA_QUALITY_RESULTS`: all PASSED.
5. [ ] Reconcile independently: net revenue for a sample month vs a hand calculation from Mongo (captured payments minus refunds, minus cancelled, ex-GST).
6. [ ] Select from every `V_*` view; fix any SQL error (Phase 4 SQL has never run on an engine).
7. [ ] Set `SNOWFLAKE_*` on the admin API; open `/admin/analytics`; confirm `/analytics/status` is reachable and data matches step 5.
8. [ ] Connect Power BI per power-bi.md; compare one KPI with the dashboard.
9. [ ] Schedule incremental runs and alert on a FAILED status. Check credit usage after a week.
10. [ ] Decide on the pre-existing issues in security.md (Overview revenue card, Dockerfile host, JWT secret strength).
