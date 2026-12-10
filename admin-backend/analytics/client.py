"""Thin, read-only Snowflake client.

NOTE: tested against a fake connector only; it has never run against a real Snowflake account.

Safety properties:
  * only the fixed SQL in queries.py is ever executed; user input is bound as parameters, never formatted in
  * the Snowflake role (GEARSWAP_API_ROLE) can only SELECT from ANALYTICS views and CONTROL.PIPELINE_RUNS
  * each statement has a timeout, and results are cached briefly to protect warehouse credits
"""
import logging
import threading
import time
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from .settings import AnalyticsSettings

log = logging.getLogger("analytics")


class AnalyticsUnavailable(Exception):
    """Snowflake is not configured or cannot be reached. The message is safe to log, not to show users."""


def _plain(value: Any) -> Any:
    """Convert Snowflake values to JSON-friendly ones."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


class SnowflakeClient:
    def __init__(self, settings: AnalyticsSettings, connector: Any = None, clock=time.monotonic):
        self.s = settings
        self._connector = connector
        self._conn = None
        self._lock = threading.Lock()
        self._cache: Dict[Tuple[str, Tuple], Tuple[float, List[Dict[str, Any]]]] = {}
        self._clock = clock

    @property
    def configured(self) -> bool:
        return self.s.configured

    # -- connection ------------------------------------------------------------------------------
    def _private_key_der(self) -> bytes:
        from cryptography.hazmat.primitives import serialization

        try:
            pem = self.s.SNOWFLAKE_PRIVATE_KEY_PATH.read_bytes()
            pw = self.s.SNOWFLAKE_PRIVATE_KEY_PASSPHRASE
            key = serialization.load_pem_private_key(pem, password=pw.encode() if pw else None)
        except Exception as exc:
            raise AnalyticsUnavailable(f"cannot load Snowflake private key: {type(exc).__name__}") from None
        return key.private_bytes(
            serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )

    def _connect(self):
        if self._connector is None:
            try:
                import snowflake.connector as connector
            except Exception as exc:
                raise AnalyticsUnavailable(f"snowflake connector not available: {exc}") from None
            self._connector = connector
        try:
            return self._connector.connect(
                account=self.s.SNOWFLAKE_ACCOUNT,
                user=self.s.SNOWFLAKE_USER,
                private_key=self._private_key_der(),
                warehouse=self.s.SNOWFLAKE_WAREHOUSE,
                role=self.s.SNOWFLAKE_ROLE,
                database=self.s.SNOWFLAKE_DATABASE,
                session_parameters={
                    "TIMEZONE": "UTC",
                    "QUERY_TAG": "gearswap-analytics-api",
                    "STATEMENT_TIMEOUT_IN_SECONDS": self.s.ANALYTICS_QUERY_TIMEOUT_SECONDS,
                },
            )
        except AnalyticsUnavailable:
            raise
        except Exception as exc:
            raise AnalyticsUnavailable(f"snowflake connect failed: {type(exc).__name__}") from None

    def _run(self, sql: str, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        if self._conn is None:
            self._conn = self._connect()
        cur = self._conn.cursor()
        try:
            cur.execute(sql, params or None)
            cols = [c[0].lower() for c in cur.description]
            return [{k: _plain(v) for k, v in zip(cols, row)} for row in cur.fetchall()]
        finally:
            cur.close()

    # -- public ----------------------------------------------------------------------------------
    def query(self, sql: str, params: Optional[Dict[str, Any]] = None, cache: bool = True) -> List[Dict[str, Any]]:
        """Run a read query (blocking; call from a worker thread). Retries once on a dead connection."""
        if not self.configured:
            raise AnalyticsUnavailable("snowflake is not configured")
        params = params or {}
        key = (sql, tuple(sorted(params.items())))
        ttl = self.s.ANALYTICS_CACHE_TTL_SECONDS
        with self._lock:
            hit = self._cache.get(key)
            if cache and ttl > 0 and hit and self._clock() - hit[0] < ttl:
                return hit[1]
            try:
                rows = self._run(sql, params)
            except AnalyticsUnavailable:
                raise
            except Exception as first:
                log.warning("analytics query failed (%s); reconnecting once", type(first).__name__)
                self._close()
                try:
                    rows = self._run(sql, params)
                except AnalyticsUnavailable:
                    raise
                except Exception as second:
                    raise AnalyticsUnavailable(f"snowflake query failed: {type(second).__name__}") from None
            if cache and ttl > 0:
                if len(self._cache) > 256:
                    self._cache.clear()
                self._cache[key] = (self._clock(), rows)
            return rows

    def _close(self):
        try:
            if self._conn is not None:
                self._conn.close()
        except Exception:
            pass
        self._conn = None

    def close(self):
        with self._lock:
            self._close()
