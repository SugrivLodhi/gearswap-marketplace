import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from pymongo import MongoClient

from src.config import Settings

BASE = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
NOW = BASE + timedelta(days=2)


@pytest.fixture(scope="session")
def mongo_client():
    uri = os.environ.get("TEST_MONGODB_URI", "mongodb://[::1]:27017")
    client = MongoClient(uri, tz_aware=True, tzinfo=timezone.utc, serverSelectionTimeoutMS=1500)
    try:
        client.admin.command("ping")
    except Exception:
        pytest.skip("no MongoDB reachable for integration tests (set TEST_MONGODB_URI)")
    yield client
    client.close()


@pytest.fixture()
def mdb(mongo_client):
    """A throwaway database, dropped after each test."""
    name = f"gearswap_pipeline_test_{uuid.uuid4().hex[:10]}"
    db = mongo_client[name]
    yield db
    mongo_client.drop_database(name)


@pytest.fixture()
def settings(tmp_path):
    return Settings(
        mongodb_uri="mongodb://unused/x", mongodb_database="x", batch_size=3, overlap_seconds=0,
        work_dir=tmp_path / "work", stale_run_minutes=120, snowflake=None,
    )
