# Security review: analytics platform

Reviewed by reading the code and tests, plus secret and artifact scans. No penetration test was done and nothing was run against real Snowflake.

## Controls in place
| Area | Control | Evidence |
|---|---|---|
| Credentials | None in code. Key-pair auth for pipeline and API; env/file based config; `*.p8`, `*.pem`, `.snowflake/` ignored. Secret scan of the new code found nothing | .gitignore; scan |
| Least privilege | Three roles. Pipeline: write RAW/STAGING/ANALYTICS/CONTROL. API: SELECT on ANALYTICS and `CONTROL.PIPELINE_RUNS` only. BI: SELECT on ANALYTICS | snowflake/sql/grants; test_setup.py |
| Access to API | Router-level `admin_required` (SUPER_ADMIN JWT). Rejected callers never reach Snowflake | test_analytics_api.py |
| Injection | API runs only fixed SQL; input is bound as parameters; ranges and limits enforced; static test that queries are SELECT-only | test_analytics_api.py |
| PII | Pipeline projection allow-list: email and password hashes are never extracted. Dimensions, facts, views and API contain no personal data; customers are an opaque key | test_transform/test_model_sql/test_analytics_api |
| Error leakage | 503 with generic text; detail only in server logs | test_analytics_api.py |
| Seeder | Refuses production, needs `ALLOW_SEED=true`, local host only unless overridden | backend analytics-seed tests |
| Container | Pipeline image runs as a non-root user; secrets mounted read-only | data-pipeline/Dockerfile, docker-compose.yml |
| Cost abuse | Warehouse auto-suspend 60 s, statement timeouts, resource monitor, 60 s API cache | snowflake/sql/warehouse |

## Known gaps and risks
1. **No rate limiting** on `/analytics/*` beyond the cache. A compromised admin token can still run many distinct queries (bounded by warehouse timeouts and the resource monitor).
2. **BI user uses a password** (Power BI's connector requires it). Restrict by network policy and rotate.
3. **Pre-existing:** the shared HS256 JWT secret means anyone holding it can mint an admin token. `JWT_SECRET` in `admin-backend/.env` should be long and random (tests warn on short keys).
4. *Fixed:* `admin-backend/Dockerfile` bound uvicorn to the invalid host `0.0.1`; it now uses `0.0.0.0`.
5. *Fixed:* the Overview revenue card summed `grandTotal`. `/stats` now returns collected money (captured minus refunds, excluding cancelled orders, incl. GST) computed from the payments collection.
6. Verified once on a real Snowflake trial (full load, quality checks, every API endpoint). Not yet verified: repeated incremental runs, the cost estimates, and Power BI (see go-live-checklist.md).
7. Two Node suites (`cart.service`, `order.service`) already failed before this work.
