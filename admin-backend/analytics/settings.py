"""Snowflake connection settings for the analytics API. All values come from the environment.

The app starts fine without them: analytics endpoints then answer 503 "not configured".
"""
from pathlib import Path
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class AnalyticsSettings(BaseSettings):
    SNOWFLAKE_ACCOUNT: Optional[str] = None
    SNOWFLAKE_USER: str = "GEARSWAP_API_USER"
    SNOWFLAKE_PRIVATE_KEY_PATH: Optional[Path] = None
    SNOWFLAKE_PRIVATE_KEY_PASSPHRASE: Optional[str] = None
    SNOWFLAKE_DATABASE: str = "GEARSWAP_ANALYTICS"
    SNOWFLAKE_WAREHOUSE: str = "GEARSWAP_API_WH"
    SNOWFLAKE_ROLE: str = "GEARSWAP_API_ROLE"
    ANALYTICS_CACHE_TTL_SECONDS: int = 60
    ANALYTICS_QUERY_TIMEOUT_SECONDS: int = 30

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def configured(self) -> bool:
        return bool(self.SNOWFLAKE_ACCOUNT and self.SNOWFLAKE_PRIVATE_KEY_PATH)
