"""SnowflakeWarehouse against a fake connector: checks the SQL it sends and its retry/safety behaviour."""
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from src.config import SnowflakeSettings
from src.load import PipelineError, SnowflakeWarehouse

SQL_DIR = Path(__file__).resolve().parents[2] / "snowflake" / "sql"


class Errors:
    class OperationalError(Exception): ...
    class InterfaceError(Exception): ...


class FakeCursor:
    def __init__(self, conn): self.conn = conn
    def execute(self, sql, params=None):
        self.conn.log.append((sql, params))
        self.result = self.conn.respond(sql, params)
    def fetchall(self): return self.result
    def close(self): pass


class FakeConn:
    def __init__(self, respond=None):
        self.log, self.scripts, self.closed = [], [], False
        self.respond = respond or (lambda sql, params: [])
    def cursor(self): return FakeCursor(self)
    def execute_string(self, sql): self.scripts.append(sql)
    def close(self): self.closed = True


class FakeConnector:
    errors = Errors
    def __init__(self, conn): self.conn, self.kwargs = conn, None
    def connect(self, **kw): self.kwargs = kw; return self.conn


@pytest.fixture()
def key_file(tmp_path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    p = tmp_path / "k.p8"
    p.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return p


def make(conn, key_file, **kw):
    s = SnowflakeSettings(account="acc", user="u", private_key_path=key_file, database="TESTDB", sql_dir=SQL_DIR)
    wh = SnowflakeWarehouse(s, connector=FakeConnector(conn), sleep=lambda _: None, **kw)
    wh.connect()
    return wh


def test_connects_with_key_pair_and_utc_session(key_file):
    conn = FakeConn()
    wh = make(conn, key_file)
    kw = wh._connector.kwargs
    assert isinstance(kw["private_key"], bytes) and "password" not in kw
    assert kw["session_parameters"]["TIMEZONE"] == "UTC"
    assert (kw["warehouse"], kw["role"], kw["database"]) == ("GEARSWAP_PIPELINE_WH", "GEARSWAP_PIPELINE_ROLE", "TESTDB")
    wh.close()
    assert conn.closed


def test_bad_key_is_a_clean_error(tmp_path):
    bad = tmp_path / "bad.p8"
    bad.write_text("not a key")
    s = SnowflakeSettings(account="a", user="u", private_key_path=bad)
    wh = SnowflakeWarehouse(s, connector=FakeConnector(FakeConn()))
    with pytest.raises(PipelineError, match="private key"):
        wh.connect()
    s2 = SnowflakeSettings(account="a", user="u", private_key_path=tmp_path / "missing.p8")
    with pytest.raises(PipelineError, match="SNOWFLAKE_PRIVATE_KEY_PATH"):
        SnowflakeWarehouse(s2, connector=FakeConnector(FakeConn())).connect()


def test_load_table_puts_then_copies_with_explicit_columns(key_file, tmp_path):
    f = tmp_path / "ORDERS_00001.csv"
    f.write_text("h\n1\n")

    def respond(sql, params):
        if sql.startswith("PUT"):
            return [("src", "tgt", 1, 1, "NONE", "GZIP", "UPLOADED", "")]
        if sql.startswith("COPY"):
            return [("f1.csv.gz", "LOADED", 5, 5, 1, 0), ("f2.csv.gz", "LOADED", 3, 3, 1, 0)]
        return []

    conn = FakeConn(respond)
    wh = make(conn, key_file)
    assert wh.load_table("ORDERS", [f], "run-1") == 8
    put, copy = (c[0] for c in conn.log)
    assert put.startswith("PUT 'file://") and "@TESTDB.RAW.GEARSWAP_STAGE/run-1/ORDERS/" in put and "OVERWRITE=TRUE" in put
    assert "COPY INTO TESTDB.RAW.ORDERS (ORDER_ID, BUYER_ID," in copy and "_BATCH_ID)" in copy
    assert "ON_ERROR = ABORT_STATEMENT" in copy and "FORMAT_NAME = 'TESTDB.RAW.CSV_FORMAT'" in copy


def test_put_failure_and_unsafe_ids_are_refused(key_file, tmp_path):
    f = tmp_path / "x.csv"; f.write_text("h\n")
    wh = make(FakeConn(lambda s, p: [("a", "b", 1, 1, "N", "G", "FAILED", "boom")] if s.startswith("PUT") else []), key_file)
    with pytest.raises(PipelineError, match="PUT"):
        wh.load_table("ORDERS", [f], "run-1")
    with pytest.raises(PipelineError, match="unsafe run id"):
        wh.load_table("ORDERS", [f], "x'; DROP TABLE y; --")
    with pytest.raises(PipelineError, match="unknown table"):
        wh.load_table("NOPE", [f], "run-1")


def test_merge_runs_in_one_transaction_and_rolls_back_on_error(key_file):
    conn = FakeConn(lambda s, p: [(3, 1)] if s.startswith("MERGE") else [(0,)] if s.startswith("DELETE") else [])
    wh = make(conn, key_file)
    out = wh.merge_entity("orders", "run-1")
    sqls = [c[0].split()[0] for c in conn.log]
    assert sqls[0] == "BEGIN" and sqls[-1] == "COMMIT"
    assert out["merge ORDERS"] == (3, 1) and set(out) == {"merge ORDERS", "merge ORDER_ITEMS", "prune ORDER_ITEMS"}
    assert all(c[1] == {"run_id": "run-1"} for c in conn.log if c[0].split()[0] in ("MERGE", "DELETE"))

    calls = []
    def boom(sql, params):
        calls.append(sql.split()[0])
        if sql.startswith("MERGE INTO TESTDB.STAGING.STG_ORDER_ITEMS"):
            raise ValueError("syntax error")
        return []
    wh2 = make(FakeConn(boom), key_file)
    with pytest.raises(ValueError):
        wh2.merge_entity("orders", "run-1")
    assert calls[0] == "BEGIN" and calls[-1] == "ROLLBACK" and "COMMIT" not in calls


def test_transient_errors_are_retried_but_not_forever(key_file):
    state = {"n": 0}
    def flaky(sql, params):
        state["n"] += 1
        if state["n"] < 3:
            raise Errors.OperationalError("network")
        return [(7,)]
    wh = make(FakeConn(flaky), key_file)
    assert wh.scalar("SELECT 1") == 7 and state["n"] == 3

    always = make(FakeConn(lambda s, p: (_ for _ in ()).throw(Errors.OperationalError("down"))), key_file)
    with pytest.raises(Errors.OperationalError):
        always.scalar("SELECT 1")

    state2 = {"n": 0}
    def sql_error(sql, params):
        state2["n"] += 1
        raise ValueError("bad sql")
    with pytest.raises(ValueError):
        make(FakeConn(sql_error), key_file).scalar("SELECT 1")
    assert state2["n"] == 1  # non-transient errors are not retried


def test_ensure_objects_requires_schemas_and_strips_use_role(key_file):
    conn = FakeConn(lambda s, p: [("t", n) for n in ("RAW", "STAGING", "ANALYTICS", "CONTROL", "PUBLIC")] if s.startswith("SHOW SCHEMAS") else [])
    wh = make(conn, key_file)
    wh.ensure_objects()
    assert len(conn.scripts) == 3
    joined = "\n".join(conn.scripts)
    assert "USE ROLE" not in joined and "{{DB}}" not in joined and "TESTDB.RAW" in joined and "CREATE TABLE IF NOT EXISTS ORDERS" in joined

    missing = make(FakeConn(lambda s, p: [("t", "RAW")] if s.startswith("SHOW") else []), key_file)
    with pytest.raises(PipelineError, match="setup.py"):
        missing.ensure_objects()


def test_watermark_and_run_sql(key_file):
    from datetime import datetime
    conn = FakeConn(lambda s, p: [("orders", datetime(2026, 1, 1, 12, 0, 0))] if "FROM TESTDB.CONTROL.PIPELINE_WATERMARKS" in s else [])
    wh = make(conn, key_file)
    wm = wh.get_watermarks()
    assert wm["orders"].tzinfo is not None and wm["orders"].hour == 12  # returned as aware UTC
    wh.set_watermark("orders", "2026-01-02 00:00:00.000", "r1")
    sql = [c for c in conn.log if c[0].startswith("MERGE INTO TESTDB.CONTROL.PIPELINE_WATERMARKS")][0][0]
    assert "WHEN MATCHED AND s.TS >= t.LAST_UPDATED_AT" in sql  # never moves backwards
    wh.start_run("r1", "FULL", "cli")
    start = [c[0] for c in conn.log if "PIPELINE_RUNS" in c[0]][0]
    assert start.startswith("MERGE INTO") and "WHEN NOT MATCHED" in start  # idempotent under retry
    wh.finish_run("r1", "FAILED", {"orders": {}}, "x" * 9000)
    update = conn.log[-1]
    assert len(update[1]["err"]) == 4000 and update[1]["status"] == "FAILED"


def test_reconcile_deletes_refuses_to_wipe_the_table(key_file, tmp_path):
    ids = tmp_path / "ids.csv"; ids.write_text("ID\n")
    def respond(sql, params):
        if sql.startswith("PUT"): return [("a", "b", 1, 1, "N", "G", "UPLOADED", "")]
        if "FROM TESTDB.STAGING.TMP_LIVE_IDS" in sql and "NOT IN" not in sql: return [(0,)]   # no live ids
        if "NOT IN" in sql and sql.startswith("SELECT"): return [(100,)]
        if sql.startswith("SELECT COUNT(*) FROM TESTDB.STAGING.STG_USERS WHERE NOT IS_DELETED"): return [(100,)]
        return []
    conn = FakeConn(respond)
    wh = make(conn, key_file)
    with pytest.raises(PipelineError, match="refusing"):
        wh.reconcile_deletes("users", [ids], "run-1")
    assert not any(c[0].startswith("UPDATE") for c in conn.log)
    assert wh.reconcile_deletes("orders", [ids], "run-1") == 0  # not a reconciled entity


# ---- Phase 4: analytics refresh ---------------------------------------------------------------
from src.load.snowflake_warehouse import split_statements  # noqa: E402


def test_split_statements_ignores_comments_and_quoted_semicolons():
    sql = "-- a; comment\nSELECT 'a;b' AS x; -- trailing; note\nSELECT 'it''s; ok';\n\n  \nSELECT 3"
    assert split_statements(sql) == ["SELECT 'a;b' AS x", "SELECT 'it''s; ok'", "SELECT 3"]
    assert split_statements("-- only a comment;\n") == []


def test_every_refresh_file_splits_into_clean_statements():
    for path in sorted((SQL_DIR / "refresh").glob("*.sql")):
        stmts = split_statements(path.read_text(encoding="utf-8"))
        assert stmts, path.name
        for s in stmts:
            assert s.split()[0].upper() in {"CREATE", "MERGE", "INSERT", "DELETE", "UPDATE"}, (path.name, s[:40])


def test_refresh_runs_prepare_outside_and_everything_else_in_one_transaction(key_file):
    conn = FakeConn(lambda s, p: [(42,)] if "COUNT(*)" in s else [])
    wh = make(conn, key_file)
    assert wh.refresh_analytics("run-1") == 42
    kinds = [c[0].split()[0].upper() for c in conn.log]
    assert kinds[0] == "CREATE"  # temp table is DDL: it must come BEFORE the transaction opens
    begin = kinds.index("BEGIN")
    assert "CREATE" not in kinds[begin:]  # DDL inside a transaction would silently commit it
    assert kinds[begin + 1:].count("MERGE") == 5 and kinds[-2] == "COMMIT"
    assert all(c[1] == {"run_id": "run-1"} for c in conn.log if c[1] is not None)
    text = "\n".join(c[0] for c in conn.log)
    assert "TESTDB.ANALYTICS.FACT_ORDERS" in text and "{{DB}}" not in text


def test_refresh_rolls_back_on_failure(key_file):
    def respond(sql, params):
        if sql.startswith("INSERT INTO TESTDB.ANALYTICS.FACT_ORDER_ITEMS"):
            raise ValueError("boom")
        return []
    conn = FakeConn(respond)
    wh = make(conn, key_file)
    with pytest.raises(ValueError):
        wh.refresh_analytics("run-1")
    kinds = [c[0].split()[0].upper() for c in conn.log]
    assert kinds[-1] == "ROLLBACK" and "COMMIT" not in kinds
