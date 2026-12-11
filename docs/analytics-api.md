# Analytics API (Phase 5)

FastAPI endpoints in `admin-backend/routers/analytics.py`, backed by `admin-backend/analytics/`. All require a `SUPER_ADMIN` JWT. They return aggregated, non-PII data from the Snowflake `ANALYTICS` views. The Node backend never queries Snowflake.

| Endpoint | Source view | Notes |
|---|---|---|
| `GET /analytics/status` | `CONTROL.PIPELINE_RUNS` | configured / reachable / last run; never fails |
| `GET /analytics/revenue/daily?date_from&date_to` | `V_REVENUE_DAILY` | default last 90 days, max 731 |
| `GET /analytics/revenue/summary?date_from&date_to` | `V_REVENUE_DAILY` | default last 30 days |
| `GET /analytics/products/top?limit&category` | `V_TOP_PRODUCTS` | limit 1-100 |
| `GET /analytics/sellers?limit` | `V_SELLER_PERFORMANCE` | limit 1-100 |
| `GET /analytics/customers/retention` | `V_CUSTOMER_RETENTION` | cohorts, no customer ids |
| `GET /analytics/customers/repeat-purchase` | `V_REPEAT_PURCHASE` | |
| `GET /analytics/sales/monthly?months` | `V_MONTHLY_SALES_TREND` | 1-120, newest first |
| `GET /analytics/inventory/demand?limit&risk` | `V_INVENTORY_DEMAND` | risk: CRITICAL/HIGH/MEDIUM/LOW |

Revenue figures follow `docs/business-metrics.md` (collected, ex-GST).

## Security and cost
- Key-pair auth as `GEARSWAP_API_USER` / `GEARSWAP_API_ROLE` (SELECT on ANALYTICS views and `CONTROL.PIPELINE_RUNS` only). No credentials in code; config via env (see `admin-backend/.env.example`).
- Only fixed SQL in `analytics/queries.py` runs. User input is a bound parameter, with enforced limits and date ranges.
- 30 s statement timeout; results cached 60 s per query to limit warehouse use (the warehouse auto-suspends after 60 s).
- Failures return 503 with a generic message; details go to server logs only.

## Verification status
Unit-tested with a fake Snowflake client (29 tests). Also run against a real Snowflake trial account: all nine endpoints return 200 with data, and unauthenticated calls get 401. On Windows hosts where the connector is blocked, run the API in Docker (`docker compose up -d admin-api`, which reads `admin-backend/.env` and mounts `admin-backend/secrets`).

Run tests: `cd admin-backend && python -m pytest tests` (needs `requirements-dev.txt`).
