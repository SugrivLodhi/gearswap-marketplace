"""Everything that talks to Snowflake. All SQL the pipeline runs is issued from this one class.

NOTE: this module has been unit-tested against a fake connector only. It has not been run
against a real Snowflake account (see data-pipeline/README.md, "Verification status").
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from ..config import SnowflakeSettings
from ..entities import SPECS
from ..retry import with_retries
from ..transform import TABLE_COLUMNS
from . import sql as sqlgen

log = logging.getLogger(__name__)

REQUIRED_SCHEMAS = {"RAW", "STAGING", "ANALYTICS", "CONTROL"}
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_USE_ROLE = re.compile(r"^\s*USE\s+ROLE\s+\w+\s*;\s*$", re.IGNORECASE | re.MULTILINE)

# Hard-delete reconciliation: entity -> (staging table, key column, soft-delete column)
RECONCILE = {"users": ("STG_USERS", "USER_ID"), "products": ("STG_PRODUCTS", "PRODUCT_ID")}


def split_statements(sql: str) -> List[str]:
    """Split a SQL script on ';' while ignoring '--' comments and quoted strings."""
    out: List[str] = []
    buf: List[str] = []
    in_str = False
    i = 0
    while i < len(sql):
        ch = sql[i]
        if in_str:
            buf.append(ch)
            if ch == "'":
                if sql[i + 1 : i + 2] == "'":  # escaped quote
                    buf.append("'")
                    i += 1
                else:
                    in_str = False
        elif ch == "'":
            in_str = True
            buf.append(ch)
        elif ch == "-" and sql[i + 1 : i + 2] == "-":
            while i < len(sql) and sql[i] != "\n":
                i += 1
            continue
        elif ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                out.append(stmt)
            buf = []
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        out.append(tail)
    return out


class PipelineError(Exception):
    """A problem the operator must fix (bad config, missing objects); not retried."""


def _safe_run_id(run_id: str) -> str:
    if not _SAFE_ID.match(run_id):
        raise PipelineError(f"unsafe run id {run_id!r}")
    return run_id


class SnowflakeWarehouse:
    def __init__(self, settings: SnowflakeSettings, *, connector: Any = None, sleep=time.sleep) -> None:
        self.s = settings
        self._connector = connector
        self._sleep = sleep
        self._conn: Any = None
        self.db = settings.database
        self._retry_on: Tuple[type, ...] = (ConnectionError, TimeoutError)

    # ---- connection -------------------------------------------------------------------------
    def connect(self) -> None:
        if self._connector is None:
            try:
                import snowflake.connector as connector  # lazy: not needed for dry runs or tests
            except Exception as exc:  # ImportError, or a blocked native library
                raise PipelineError(f"snowflake-connector-python could not be loaded: {exc}") from None
            self._connector = connector
        errors = getattr(self._connector, "errors", None)
        if errors is not None:
            self._retry_on += tuple(
                getattr(errors, name) for name in ("OperationalError", "InterfaceError") if hasattr(errors, name)
            )
        self._conn = self._connector.connect(
            account=self.s.account,
            user=self.s.user,
            private_key=self._private_key_der(),
            warehouse=self.s.warehouse,
            role=self.s.role,
            database=self.db,
            session_parameters={"TIMEZONE": "UTC", "QUERY_TAG": "gearswap-data-pipeline"},
        )

    def _private_key_der(self) -> bytes:
        from cryptography.hazmat.primitives import serialization

        try:
            pem = self.s.private_key_path.read_bytes()
        except OSError as exc:
            raise PipelineError(f"cannot read SNOWFLAKE_PRIVATE_KEY_PATH: {exc.strerror}") from None
        passphrase = self.s.private_key_passphrase.encode() if self.s.private_key_passphrase else None
        try:
            key = serialization.load_pem_private_key(pem, password=passphrase)
        except (ValueError, TypeError) as exc:
            raise PipelineError(f"cannot load private key: {type(exc).__name__}") from None
        return key.private_bytes(
            encoding=serialization.Encoding.DER,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    # ---- primitives -------------------------------------------------------------------------
    def _run(self, sql: str, params: Optional[dict] = None) -> List[tuple]:
        cur = self._conn.cursor()
        try:
            cur.execute(sql, params) if params is not None else cur.execute(sql)
            return list(cur.fetchall())
        finally:
            cur.close()

    def execute(self, sql: str, params: Optional[dict] = None, *, what: str = "statement") -> List[tuple]:
        """Run one statement with bounded retries on transient errors. Use only for idempotent SQL."""
        return with_retries(lambda: self._run(sql, params), retry_on=self._retry_on, what=what, sleep=self._sleep)

    def scalar(self, sql: str, params: Optional[dict] = None) -> Any:
        rows = self.execute(sql, params, what="query")
        return rows[0][0] if rows else None

    def _transaction(self, statements: Sequence[Tuple[str, str]], params: dict, what: str) -> List[Tuple[str, tuple]]:
        """All statements commit together or not at all; the whole transaction is retried on transient errors."""

        def attempt() -> List[Tuple[str, tuple]]:
            results: List[Tuple[str, tuple]] = []
            self._run("BEGIN")
            try:
                for label, stmt in statements:
                    rows = self._run(stmt, params)
                    results.append((label, rows[0] if rows else ()))
                self._run("COMMIT")
                return results
            except BaseException:
                try:
                    self._run("ROLLBACK")
                except Exception:  # connection may already be gone; the original error matters more
                    pass
                raise

        return with_retries(attempt, retry_on=self._retry_on, what=what, sleep=self._sleep)

    # ---- setup / safety ---------------------------------------------------------------------
    def ensure_objects(self) -> None:
        """Verify the database/schemas exist and create any missing RAW/STAGING/CONTROL tables.

        The pipeline role cannot create databases or schemas (least privilege): if they are
        missing, setup.py must be run by an admin. Table DDL is the same IF NOT EXISTS SQL that
        setup.py runs, minus its USE ROLE lines.
        """
        schemas = {str(r[1]).upper() for r in self.execute(f"SHOW SCHEMAS IN DATABASE {self.db}", what="show schemas")}
        missing = REQUIRED_SCHEMAS - schemas
        if missing:
            raise PipelineError(
                f"database {self.db} is missing schemas {sorted(missing)}; run snowflake/setup.py as an admin first"
            )
        table_dir = self.s.sql_dir / "tables"
        files = sorted(table_dir.glob("*.sql"))
        if not files:
            raise PipelineError(f"no table DDL found in {table_dir}")
        for path in files:
            ddl = _USE_ROLE.sub("", path.read_text(encoding="utf-8")).replace("{{DB}}", self.db)
            with_retries(lambda ddl=ddl: self._conn.execute_string(ddl), retry_on=self._retry_on, what=f"ddl {path.name}", sleep=self._sleep)

    # ---- run bookkeeping --------------------------------------------------------------------
    def find_active_run(self, stale_minutes: int) -> Optional[str]:
        rows = self.execute(
            f"SELECT RUN_ID FROM {self.db}.CONTROL.PIPELINE_RUNS WHERE STATUS = 'RUNNING' "
            f"AND STARTED_AT > DATEADD(minute, -%(m)s, SYSDATE()) ORDER BY STARTED_AT DESC LIMIT 1",
            {"m": int(stale_minutes)},
            what="active run check",
        )
        return rows[0][0] if rows else None

    def start_run(self, run_id: str, mode: str, triggered_by: str) -> None:
        self.execute(
            f"MERGE INTO {self.db}.CONTROL.PIPELINE_RUNS t USING (SELECT %(run_id)s AS RUN_ID) s ON t.RUN_ID = s.RUN_ID "
            f"WHEN NOT MATCHED THEN INSERT (RUN_ID, MODE, TRIGGERED_BY, STATUS, STARTED_AT) "
            f"VALUES (%(run_id)s, %(mode)s, %(by)s, 'RUNNING', SYSDATE())",
            {"run_id": run_id, "mode": mode, "by": triggered_by[:100]},
            what="start run",
        )

    def finish_run(self, run_id: str, status: str, rows_by_entity: dict, error: Optional[str]) -> None:
        self.execute(
            f"UPDATE {self.db}.CONTROL.PIPELINE_RUNS SET STATUS = %(status)s, FINISHED_AT = SYSDATE(), "
            f"ROWS_BY_ENTITY = PARSE_JSON(%(rows)s), ERROR_MESSAGE = %(err)s WHERE RUN_ID = %(run_id)s",
            {"status": status, "rows": json.dumps(rows_by_entity), "err": (error or None) and error[:4000], "run_id": run_id},
            what="finish run",
        )

    def recent_runs(self, limit: int = 10) -> List[tuple]:
        return self.execute(
            f"SELECT RUN_ID, MODE, TRIGGERED_BY, STATUS, STARTED_AT, FINISHED_AT, ERROR_MESSAGE "
            f"FROM {self.db}.CONTROL.PIPELINE_RUNS ORDER BY STARTED_AT DESC LIMIT {int(limit)}",
            what="recent runs",
        )

    def get_watermarks(self) -> Dict[str, datetime]:
        rows = self.execute(f"SELECT ENTITY, LAST_UPDATED_AT FROM {self.db}.CONTROL.PIPELINE_WATERMARKS", what="watermarks")
        out = {}
        for entity, ts in rows:
            out[str(entity)] = ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)
        return out

    def set_watermark(self, entity: str, ts: str, run_id: str) -> None:
        """Advance (never move back) the high-water mark. ts is 'YYYY-MM-DD HH:MM:SS.mmm' UTC."""
        self.execute(
            f"MERGE INTO {self.db}.CONTROL.PIPELINE_WATERMARKS t "
            f"USING (SELECT %(entity)s AS ENTITY, TO_TIMESTAMP_NTZ(%(ts)s) AS TS, %(run_id)s AS RUN_ID) s ON t.ENTITY = s.ENTITY "
            f"WHEN MATCHED AND s.TS >= t.LAST_UPDATED_AT THEN UPDATE SET LAST_UPDATED_AT = s.TS, LAST_RUN_ID = s.RUN_ID, UPDATED_AT = SYSDATE() "
            f"WHEN NOT MATCHED THEN INSERT (ENTITY, LAST_UPDATED_AT, LAST_RUN_ID) VALUES (s.ENTITY, s.TS, s.RUN_ID)",
            {"entity": entity, "ts": ts, "run_id": run_id},
            what="set watermark",
        )

    def record_quality(self, run_id: str, results: Iterable[Any]) -> None:
        self.execute(f"DELETE FROM {self.db}.CONTROL.DATA_QUALITY_RESULTS WHERE RUN_ID = %(r)s", {"r": run_id}, what="clear dq")
        for r in results:
            self.execute(
                f"INSERT INTO {self.db}.CONTROL.DATA_QUALITY_RESULTS "
                f"(RUN_ID, CHECK_NAME, ENTITY, SOURCE_COUNT, TARGET_COUNT, PASSED, DETAILS) "
                f"SELECT %(run_id)s, %(name)s, %(entity)s, %(src)s, %(tgt)s, %(passed)s, PARSE_JSON(%(details)s)",
                {
                    "run_id": run_id, "name": r.name, "entity": r.entity, "src": r.source_count,
                    "tgt": r.target_count, "passed": r.passed, "details": json.dumps(r.details),
                },
                what="record dq",
            )

    # ---- loading ----------------------------------------------------------------------------
    def load_table(self, table: str, files: Sequence[Path], run_id: str) -> int:
        """PUT the CSV batch files to the internal stage, then COPY INTO the RAW table. Returns rows loaded."""
        run_id = _safe_run_id(run_id)
        if table not in TABLE_COLUMNS:
            raise PipelineError(f"unknown table {table}")
        stage_path = f"@{self.db}.RAW.GEARSWAP_STAGE/{run_id}/{table}/"
        for path in files:
            uri = Path(path).resolve().as_posix().replace("'", "\\'")
            rows = self.execute(f"PUT 'file://{uri}' {stage_path} AUTO_COMPRESS=TRUE OVERWRITE=TRUE", what=f"put {table}")
            if rows and str(rows[0][6]).upper() not in ("UPLOADED", "SKIPPED"):  # PUT result column 7 = status
                raise PipelineError(f"PUT {Path(path).name} reported status {rows[0][6]}")
        cols = ", ".join(c for c in TABLE_COLUMNS[table])
        result = self.execute(
            f"COPY INTO {self.db}.RAW.{table} ({cols}) FROM {stage_path} "
            f"FILE_FORMAT = (FORMAT_NAME = '{self.db}.RAW.CSV_FORMAT') ON_ERROR = ABORT_STATEMENT PURGE = TRUE",
            what=f"copy {table}",
        )
        # COPY result rows: (file, status, rows_parsed, rows_loaded, ...). A "0 files" notice is a single text row.
        return sum(int(r[3]) for r in result if len(r) > 3 and str(r[1]).upper() == "LOADED")

    def merge_entity(self, entity: str, run_id: str) -> Dict[str, tuple]:
        """Merge this run's RAW rows into STAGING for one entity, atomically. Returns per-statement row counts."""
        run_id = _safe_run_id(run_id)
        results = self._transaction(sqlgen.statements_for_entity(self.db, entity), {"run_id": run_id}, f"merge {entity}")
        return {label: counts for label, counts in results}

    def refresh_analytics(self, run_id: str) -> int:
        """Rebuild dimensions and the facts of every order touched by this run (sql/refresh/*.sql).

        00_prepare.sql builds a temp table of affected orders (DDL, so outside the transaction);
        the remaining files run as ONE transaction so readers never see a half-updated model.
        Returns the number of orders refreshed.
        """
        run_id = _safe_run_id(run_id)
        folder = self.s.sql_dir / "refresh"
        files = sorted(folder.glob("*.sql"))
        if not files:
            raise PipelineError(f"no refresh SQL found in {folder}")
        statements: List[Tuple[str, str]] = []
        for path in files:
            text = path.read_text(encoding="utf-8").replace("{{DB}}", self.db)
            for n, stmt in enumerate(split_statements(text), start=1):
                statements.append((f"{path.name}#{n}", stmt))
        prepare = [s for label, s in statements if label.startswith("00_")]
        rest = [(label, s) for label, s in statements if not label.startswith("00_")]
        params = {"run_id": run_id}
        for stmt in prepare:
            with_retries(lambda stmt=stmt: self._run(stmt, params), retry_on=self._retry_on, what="refresh prepare", sleep=self._sleep)
        self._transaction(rest, params, "refresh analytics")
        return int(self.scalar(f"SELECT COUNT(*) FROM {self.db}.STAGING.TMP_AFFECTED_ORDERS") or 0)

    def staging_row_count(self, raw_table: str) -> int:
        return int(self.scalar(f"SELECT COUNT(*) FROM {self.db}.STAGING.STG_{raw_table}") or 0)

    # ---- hard deletes -----------------------------------------------------------------------
    def reconcile_deletes(self, entity: str, id_files: Sequence[Path], run_id: str, *, max_fraction: float = 0.2) -> int:
        """Mark STAGING rows whose source document no longer exists as IS_DELETED.

        id_files hold EVERY live _id in scope (header row + one id per line). Refuses to proceed if
        that would flag more than max_fraction of the table: a wrong database or an empty
        collection must not wipe the warehouse. Returns the number of rows marked.
        """
        if entity not in RECONCILE:
            return 0
        run_id = _safe_run_id(run_id)
        table, key = RECONCILE[entity]
        stg = f"{self.db}.STAGING.{table}"
        tmp = f"{self.db}.STAGING.TMP_LIVE_IDS"
        stage_path = f"@{self.db}.RAW.GEARSWAP_STAGE/{run_id}/_live_ids_{entity}/"

        self._run(f"CREATE OR REPLACE TEMPORARY TABLE {tmp} (ID VARCHAR(24))")  # session-scoped, so no retry wrapper
        for path in id_files:
            uri = Path(path).resolve().as_posix().replace("'", "\\'")
            self.execute(f"PUT 'file://{uri}' {stage_path} AUTO_COMPRESS=TRUE OVERWRITE=TRUE", what="put ids")
        self.execute(
            f"COPY INTO {tmp} FROM {stage_path} FILE_FORMAT = (FORMAT_NAME = '{self.db}.RAW.CSV_FORMAT') PURGE = TRUE",
            what="copy ids",
        )
        live = int(self.scalar(f"SELECT COUNT(*) FROM {tmp}") or 0)
        total = int(self.scalar(f"SELECT COUNT(*) FROM {stg} WHERE NOT IS_DELETED") or 0)
        gone = int(self.scalar(f"SELECT COUNT(*) FROM {stg} WHERE NOT IS_DELETED AND {key} NOT IN (SELECT ID FROM {tmp})") or 0)
        if total and (live == 0 or gone > total * max_fraction):
            raise PipelineError(
                f"refusing to mark {gone} of {total} {entity} as deleted ({live} live ids found); "
                f"check that the pipeline points at the right MongoDB"
            )
        if gone:
            self.execute(
                f"UPDATE {stg} SET IS_DELETED = TRUE, _LOADED_AT = SYSDATE() "
                f"WHERE NOT IS_DELETED AND {key} NOT IN (SELECT ID FROM {tmp})",
                what=f"mark deleted {entity}",
            )
        return gone
