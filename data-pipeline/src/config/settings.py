"""Configuration, read from environment variables only. Secrets never have defaults."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

from pymongo.uri_parser import parse_uri

REPO_ROOT = Path(__file__).resolve().parents[3]


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class SnowflakeSettings:
    account: str
    user: str
    private_key_path: Path
    database: str = "GEARSWAP_ANALYTICS"
    warehouse: str = "GEARSWAP_PIPELINE_WH"
    role: str = "GEARSWAP_PIPELINE_ROLE"
    private_key_passphrase: Optional[str] = None
    sql_dir: Path = REPO_ROOT / "snowflake" / "sql"


@dataclass(frozen=True)
class Settings:
    mongodb_uri: str
    mongodb_database: str
    batch_size: int
    overlap_seconds: int
    work_dir: Path
    stale_run_minutes: int
    snowflake: Optional[SnowflakeSettings]

    def require_snowflake(self) -> SnowflakeSettings:
        if self.snowflake is None:
            raise ConfigError(
                "Snowflake is not configured: set SNOWFLAKE_ACCOUNT, SNOWFLAKE_USER and "
                "SNOWFLAKE_PRIVATE_KEY_PATH (or use --dry-run)"
            )
        return self.snowflake


_IDENT = re.compile(r"[A-Z][A-Z0-9_]*")


def _int(env: Mapping[str, str], name: str, default: int, lo: int, hi: int) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    if not raw.isdigit() or not lo <= int(raw) <= hi:
        raise ConfigError(f"{name} must be an integer between {lo} and {hi}")
    return int(raw)


def _ident(env: Mapping[str, str], name: str, default: str) -> str:
    value = env.get(name, default).strip().upper()
    if not _IDENT.fullmatch(value):
        raise ConfigError(f"{name} must be an unquoted Snowflake identifier (A-Z, 0-9, _)")
    return value


def load_settings(env: Optional[Mapping[str, str]] = None) -> Settings:
    """Build Settings from the environment (a .env file is loaded first when python-dotenv is present)."""
    if env is None:
        try:
            from dotenv import load_dotenv

            load_dotenv()
        except ImportError:
            pass
        env = os.environ

    uri = env.get("MONGODB_URI", "").strip()
    if not uri:
        raise ConfigError("MONGODB_URI is not set")
    database = env.get("MONGODB_DATABASE", "").strip()
    if not database:
        try:
            database = parse_uri(uri).get("database") or ""
        except Exception:
            database = ""
    if not database:
        raise ConfigError("set MONGODB_DATABASE or include the database name in MONGODB_URI")

    snowflake = None
    account = env.get("SNOWFLAKE_ACCOUNT", "").strip()
    if account:
        user = env.get("SNOWFLAKE_USER", "").strip()
        key_path = env.get("SNOWFLAKE_PRIVATE_KEY_PATH", "").strip()
        if not user or not key_path:
            raise ConfigError("SNOWFLAKE_USER and SNOWFLAKE_PRIVATE_KEY_PATH are required with SNOWFLAKE_ACCOUNT")
        snowflake = SnowflakeSettings(
            account=account,
            user=user,
            private_key_path=Path(key_path),
            database=_ident(env, "SNOWFLAKE_DATABASE", "GEARSWAP_ANALYTICS"),
            warehouse=_ident(env, "SNOWFLAKE_WAREHOUSE", "GEARSWAP_PIPELINE_WH"),
            role=_ident(env, "SNOWFLAKE_ROLE", "GEARSWAP_PIPELINE_ROLE"),
            private_key_passphrase=env.get("SNOWFLAKE_PRIVATE_KEY_PASSPHRASE") or None,
            sql_dir=Path(env["SNOWFLAKE_SQL_DIR"]) if env.get("SNOWFLAKE_SQL_DIR") else REPO_ROOT / "snowflake" / "sql",
        )

    return Settings(
        mongodb_uri=uri,
        mongodb_database=database,
        batch_size=_int(env, "PIPELINE_BATCH_SIZE", 5000, 1, 100_000),
        overlap_seconds=_int(env, "PIPELINE_OVERLAP_SECONDS", 300, 0, 86_400),
        work_dir=Path(env.get("PIPELINE_WORK_DIR") or ".pipeline_work"),
        stale_run_minutes=_int(env, "PIPELINE_STALE_RUN_MINUTES", 120, 1, 10_080),
        snowflake=snowflake,
    )
