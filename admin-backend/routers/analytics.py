"""Analytics APIs (Phase 5). Super-admin only. Aggregated, non-PII data read from Snowflake ANALYTICS views.

The Node backend never touches Snowflake; the dashboard calls these endpoints.
"""
import logging
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool

from analytics import queries
from analytics.client import AnalyticsUnavailable, SnowflakeClient
from analytics.settings import AnalyticsSettings
from auth import admin_required

log = logging.getLogger("analytics")
router = APIRouter(prefix="/analytics", tags=["Analytics"], dependencies=[Depends(admin_required)])

MAX_RANGE_DAYS = 731
_client: Optional[SnowflakeClient] = None


def get_client() -> SnowflakeClient:
    """FastAPI dependency (overridden in tests)."""
    global _client
    if _client is None:
        _client = SnowflakeClient(AnalyticsSettings())
    return _client


async def _run(client: SnowflakeClient, sql: str, params: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    try:
        return await run_in_threadpool(client.query, sql, params)
    except AnalyticsUnavailable as exc:
        log.error("analytics unavailable: %s", exc)  # detail stays in the logs, not in the response
        if not client.configured:
            raise HTTPException(503, "Analytics is not configured")
        raise HTTPException(503, "Analytics warehouse is temporarily unavailable")


def _date_range(date_from: Optional[date], date_to: Optional[date], default_days: int = 90) -> Dict[str, date]:
    end = date_to or date.today()
    start = date_from or end - timedelta(days=default_days - 1)
    if start > end:
        raise HTTPException(422, "date_from must be on or before date_to")
    if (end - start).days > MAX_RANGE_DAYS:
        raise HTTPException(422, f"date range may not exceed {MAX_RANGE_DAYS} days")
    return {"date_from": start, "date_to": end}


@router.get("/status")
async def status(client: SnowflakeClient = Depends(get_client)):
    """Is analytics configured, and how fresh is the data? Never fails when Snowflake is down."""
    out: Dict[str, Any] = {"configured": client.configured, "reachable": False, "last_run": None, "last_success_at": None}
    if not client.configured:
        return out
    try:
        runs = await run_in_threadpool(client.query, queries.LAST_PIPELINE_RUN, None)
        ok = await run_in_threadpool(client.query, queries.LAST_SUCCESSFUL_RUN, None)
    except AnalyticsUnavailable as exc:
        log.error("analytics status check failed: %s", exc)
        return out
    out.update(reachable=True, last_run=runs[0] if runs else None, last_success_at=ok[0]["finished_at"] if ok else None)
    return out


@router.get("/revenue/daily")
async def revenue_daily(date_from: Optional[date] = None, date_to: Optional[date] = None,
                        client: SnowflakeClient = Depends(get_client)):
    """Net revenue (collected, ex-GST) per day. Days without orders appear as zeros. Default: last 90 days."""
    p = _date_range(date_from, date_to)
    return {"from": p["date_from"], "to": p["date_to"], "rows": await _run(client, queries.REVENUE_DAILY, p)}


@router.get("/revenue/summary")
async def revenue_summary(date_from: Optional[date] = None, date_to: Optional[date] = None,
                          client: SnowflakeClient = Depends(get_client)):
    """Totals over a date range. Default: last 30 days."""
    p = _date_range(date_from, date_to, default_days=30)
    rows = await _run(client, queries.REVENUE_SUMMARY, p)
    return {"from": p["date_from"], "to": p["date_to"], **(rows[0] if rows else {})}


@router.get("/products/top")
async def top_products(limit: int = Query(20, ge=1, le=100), category: Optional[str] = Query(None, max_length=100),
                       client: SnowflakeClient = Depends(get_client)):
    return {"rows": await _run(client, queries.TOP_PRODUCTS, {"limit": limit, "category": category})}


@router.get("/sellers")
async def seller_performance(limit: int = Query(20, ge=1, le=100), client: SnowflakeClient = Depends(get_client)):
    return {"rows": await _run(client, queries.SELLERS, {"limit": limit})}


@router.get("/customers/retention")
async def customer_retention(client: SnowflakeClient = Depends(get_client)):
    """Monthly cohorts: share of each cohort still buying N months later. Customers are never identified."""
    return {"rows": await _run(client, queries.RETENTION)}


@router.get("/customers/repeat-purchase")
async def repeat_purchase(client: SnowflakeClient = Depends(get_client)):
    rows = await _run(client, queries.REPEAT_PURCHASE)
    return rows[0] if rows else {}


@router.get("/sales/monthly")
async def monthly_trend(months: int = Query(24, ge=1, le=120), client: SnowflakeClient = Depends(get_client)):
    """Newest month first. IS_PARTIAL_MONTH marks a month still in progress."""
    return {"rows": await _run(client, queries.MONTHLY_TREND, {"months": months})}


@router.get("/inventory/demand")
async def inventory_demand(limit: int = Query(50, ge=1, le=200),
                           risk: Optional[Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]] = None,
                           client: SnowflakeClient = Depends(get_client)):
    """Variants ordered by days of stock cover, lowest first."""
    return {"rows": await _run(client, queries.INVENTORY_DEMAND, {"limit": limit, "risk": risk})}
