"""Analytics API tests. Snowflake is replaced by a fake client: nothing here touches a real warehouse."""
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import jwt
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import os  # noqa: E402

os.environ.setdefault("MONGODB_URI", "mongodb://localhost:27017")
os.environ.setdefault("JWT_SECRET", "test-secret")

from fastapi.testclient import TestClient  # noqa: E402

from analytics import queries  # noqa: E402
from analytics.client import AnalyticsUnavailable, SnowflakeClient  # noqa: E402
from analytics.settings import AnalyticsSettings  # noqa: E402
from config import settings  # noqa: E402
from routers import analytics as api  # noqa: E402
from main import app  # noqa: E402


class FakeClient:
    def __init__(self, configured=True, fail=False, rows=None):
        self.configured, self.fail, self.rows, self.calls = configured, fail, rows or [{"x": 1, "finished_at": None}], []

    def query(self, sql, params=None, cache=True):
        self.calls.append((sql, params))
        if self.fail:
            raise AnalyticsUnavailable("secret internal detail: account abc123 key /secrets/api.p8")
        return self.rows


def token(role="SUPER_ADMIN"):
    return {"Authorization": "Bearer " + jwt.encode({"sub": "1", "role": role}, settings.JWT_SECRET, algorithm="HS256")}


@pytest.fixture
def fake():
    f = FakeClient()
    app.dependency_overrides[api.get_client] = lambda: f
    yield f
    app.dependency_overrides.clear()


@pytest.fixture
def http():
    return TestClient(app)


ENDPOINTS = ["/analytics/status", "/analytics/revenue/daily", "/analytics/revenue/summary", "/analytics/products/top",
             "/analytics/sellers", "/analytics/customers/retention", "/analytics/customers/repeat-purchase",
             "/analytics/sales/monthly", "/analytics/inventory/demand"]


@pytest.mark.parametrize("path", ENDPOINTS)
def test_requires_authentication_and_super_admin(http, fake, path):
    assert http.get(path).status_code == 401
    assert http.get(path, headers=token("BUYER")).status_code == 403
    assert http.get(path, headers=token("SELLER")).status_code == 403
    assert http.get(path, headers=token()).status_code == 200
    assert len(fake.calls) <= 2  # status runs two queries; nothing ran for rejected callers


def test_rejected_callers_never_reach_snowflake(http, fake):
    http.get("/analytics/revenue/daily", headers=token("BUYER"))
    http.get("/analytics/revenue/daily")
    assert fake.calls == []


def test_daily_revenue_defaults_to_last_90_days_and_binds_dates(http, fake):
    r = http.get("/analytics/revenue/daily", headers=token())
    sql, params = fake.calls[0]
    assert sql == queries.REVENUE_DAILY
    assert params["date_to"] == date.today() and (params["date_to"] - params["date_from"]).days == 89
    assert r.json()["rows"] == [{"x": 1, "finished_at": None}]


def test_date_validation(http, fake):
    h = token()
    assert http.get("/analytics/revenue/daily?date_from=2024-02-01&date_to=2024-01-01", headers=h).status_code == 422
    assert http.get("/analytics/revenue/daily?date_from=2020-01-01&date_to=2024-01-01", headers=h).status_code == 422
    assert http.get("/analytics/revenue/daily?date_from=not-a-date", headers=h).status_code == 422
    assert fake.calls == []


@pytest.mark.parametrize("path", ["/analytics/products/top?limit=0", "/analytics/products/top?limit=101",
                                  "/analytics/sellers?limit=-1", "/analytics/sales/monthly?months=500",
                                  "/analytics/inventory/demand?limit=1000", "/analytics/inventory/demand?risk=BOGUS"])
def test_limits_are_enforced(http, fake, path):
    assert http.get(path, headers=token()).status_code == 422
    assert fake.calls == []


def test_user_input_is_only_ever_a_bound_parameter(http, fake):
    evil = "x'; DROP TABLE ANALYTICS.FACT_ORDERS; --"
    assert http.get("/analytics/products/top", params={"category": evil}, headers=token()).status_code == 200
    sql, params = fake.calls[0]
    assert evil not in sql and params["category"] == evil


def test_unconfigured_returns_503_and_status_stays_200(http):
    f = FakeClient(configured=False, fail=True)
    app.dependency_overrides[api.get_client] = lambda: f
    try:
        r = http.get("/analytics/sellers", headers=token())
        assert r.status_code == 503 and r.json()["detail"] == "Analytics is not configured"
        s = http.get("/analytics/status", headers=token()).json()
        assert s == {"configured": False, "reachable": False, "last_run": None, "last_success_at": None}
    finally:
        app.dependency_overrides.clear()


def test_warehouse_failure_returns_503_without_leaking_details(http):
    f = FakeClient(fail=True)
    app.dependency_overrides[api.get_client] = lambda: f
    try:
        r = http.get("/analytics/sellers", headers=token())
        assert r.status_code == 503
        assert "abc123" not in r.text and "p8" not in r.text
        assert http.get("/analytics/status", headers=token()).json()["reachable"] is False
    finally:
        app.dependency_overrides.clear()


def test_status_reports_freshness(http, fake):
    fake.rows = [{"run_id": "r1", "status": "SUCCESS", "finished_at": "2026-01-01T00:00:00"}]
    s = http.get("/analytics/status", headers=token()).json()
    assert s["reachable"] and s["last_run"]["run_id"] == "r1" and s["last_success_at"] == "2026-01-01T00:00:00"


# ---- static checks over the SQL the API can run -------------------------------------------------
ALL_SQL = {n: v for n, v in vars(queries).items() if n.isupper() and isinstance(v, str)}


def test_only_known_analytics_objects_are_read():
    created = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT.parent / "snowflake/sql/analytics").glob("*.sql"))
    views = set(re.findall(r"CREATE OR REPLACE VIEW (\w+)", created))
    for name, sql in ALL_SQL.items():
        for obj in re.findall(r"\b(?:FROM|JOIN)\s+([\w.]+)", sql):
            schema, _, table = obj.partition(".")
            assert (schema, table) == ("CONTROL", "PIPELINE_RUNS") or (schema == "ANALYTICS" and table in views), (name, obj)


def test_queries_are_read_only_and_parameterised():
    for name, sql in ALL_SQL.items():
        assert sql.strip().upper().startswith("SELECT"), name
        assert not re.search(r"\b(INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|CREATE|GRANT|COPY|PUT)\b", sql, re.I), name
        assert ";" not in sql, name
        assert set(re.findall(r"%\((\w+)\)s", sql)) <= {"date_from", "date_to", "limit", "category", "months", "risk"}, name
        assert "%" not in re.sub(r"%\(\w+\)s", "", sql), name


def test_no_personal_data_columns_are_selected_or_exposed():
    for name, sql in ALL_SQL.items():
        assert not re.search(r"email|password|phone|address|customer_key|buyer", sql, re.I), name
    views = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT.parent / "snowflake/sql/analytics").glob("*.sql"))
    # views read by SELECT * must not expose customer identity
    for v in ("V_TOP_PRODUCTS", "V_SELLER_PERFORMANCE", "V_CUSTOMER_RETENTION", "V_MONTHLY_SALES_TREND", "V_INVENTORY_DEMAND"):
        body = re.split(rf"CREATE OR REPLACE VIEW {v}\b", views)[1].split("CREATE OR REPLACE VIEW")[0]
        final_select = body.rsplit("SELECT", 1)[-1]
        assert "CUSTOMER_KEY" not in final_select and "EMAIL" not in final_select, v


# ---- client ---------------------------------------------------------------------------------------
class Cur:
    def __init__(self, conn):
        self.c, self.description = conn, [("A",), ("B",)]

    def execute(self, sql, params=None):
        self.c.log.append((sql, params))
        if self.c.fail_next:
            self.c.fail_next -= 1
            raise RuntimeError("connection reset")

    def fetchall(self):
        from decimal import Decimal
        return [(Decimal("1.50"), date(2026, 1, 1))]

    def close(self):
        pass


class Conn:
    def __init__(self, fail_next=0):
        self.log, self.fail_next, self.closed = [], fail_next, False

    def cursor(self):
        return Cur(self)

    def close(self):
        self.closed = True


class Connector:
    def __init__(self, conns):
        self.conns, self.kwargs = list(conns), []

    def connect(self, **kw):
        self.kwargs.append(kw)
        return self.conns.pop(0)


def make_client(conns, ttl=60, clock=None, **kw):
    s = AnalyticsSettings(SNOWFLAKE_ACCOUNT="acct", SNOWFLAKE_PRIVATE_KEY_PATH=Path("k.p8"),
                          ANALYTICS_CACHE_TTL_SECONDS=ttl, _env_file=None, **kw)
    c = SnowflakeClient(s, connector=Connector(conns), clock=clock or (lambda: 0.0))
    c._private_key_der = lambda: b"der"
    return c


def test_client_converts_values_lowercases_columns_and_connects_with_api_role():
    c = make_client([Conn()])
    assert c.query("SELECT 1") == [{"a": 1.5, "b": "2026-01-01"}]
    kw = c._connector.kwargs[0]
    assert kw["role"] == "GEARSWAP_API_ROLE" and kw["warehouse"] == "GEARSWAP_API_WH" and kw["user"] == "GEARSWAP_API_USER"
    assert kw["session_parameters"]["STATEMENT_TIMEOUT_IN_SECONDS"] == 30 and "password" not in kw


def test_client_caches_within_ttl_and_expires():
    t = [0.0]
    conn = Conn()
    c = make_client([conn], ttl=60, clock=lambda: t[0])
    c.query("SELECT 1", {"p": 1}); c.query("SELECT 1", {"p": 1})
    assert len(conn.log) == 1
    c.query("SELECT 1", {"p": 2})
    assert len(conn.log) == 2
    t[0] = 61
    c.query("SELECT 1", {"p": 1})
    assert len(conn.log) == 3


def test_client_reconnects_once_then_gives_up():
    c = make_client([Conn(fail_next=1), Conn()])
    assert c.query("SELECT 1")
    c = make_client([Conn(fail_next=1), Conn(fail_next=1)])
    with pytest.raises(AnalyticsUnavailable):
        c.query("SELECT 1")


def test_unconfigured_client_never_connects():
    s = AnalyticsSettings(_env_file=None)
    c = SnowflakeClient(s, connector=Connector([]))
    with pytest.raises(AnalyticsUnavailable):
        c.query("SELECT 1")
    assert c._connector.kwargs == []
