# Analytics platform: architecture and runbook

```
MongoDB ──► data-pipeline (Python) ──► Snowflake
 (app data)   extract · validate · load     RAW (append-only) → STAGING (latest per key) → ANALYTICS (star schema + views)
                                                                        │                         │
                                                              FastAPI /analytics/*          Power BI (BI user)
                                                                        │
                                                              Next.js /admin/analytics
```
Node/Express never queries Snowflake. Only the pipeline writes; the API and BI roles are read-only.

| Phase | Where | Doc |
|---|---|---|
| 1 model changes, dev seeder | `backend/` | analytics-phase1.md |
| 2 Snowflake setup | `snowflake/` | snowflake/README.md |
| 3 pipeline | `data-pipeline/` | data-pipeline/README.md |
| 4 dimensional model, views | `snowflake/sql/{dimensions,facts,refresh,analytics}` | dimensional-model.md, business-metrics.md |
| 5 API | `admin-backend/analytics`, `routers/analytics.py` | analytics-api.md |
| 6 dashboard, Power BI | `frontend/app/admin/analytics` | power-bi.md |

## Runbook
- **Run the pipeline:** `python -m src.cli run` (incremental), `--full` (everything; do this once after deploying Phase 4), `--dry-run --out DIR` (CSV only, no Snowflake). `status` shows recent runs. Exit codes: 0 ok, 1 failed, 2 config.
- **Schedule:** run incrementally from cron, Task Scheduler or your orchestrator. A run lock prevents overlap; a lock is treated as stale after 120 minutes.
- **A run failed:** read the error with `status`. Loads are idempotent and the watermark only advances after a successful merge, so just re-run. A failed data-quality check marks the run FAILED but does not roll data back: investigate `CONTROL.DATA_QUALITY_RESULTS`.
- **Numbers look wrong:** compare `V_*` views against FACT tables, then facts against STAGING (the pipeline's `fact_vs_staging` and `revenue_*` checks do this each run).
- **Rebuild everything:** `run --full` re-merges all entities and recomputes all facts. Safe to repeat.
- **Rotate keys:** generate a new key pair, re-run `snowflake/setup.py` with the new public key, replace the private key file.
- **Dashboard says "not configured":** set the `SNOWFLAKE_*` variables on the admin API (`admin-backend/.env.example`).
