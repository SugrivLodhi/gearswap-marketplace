"""Batch extraction from MongoDB using keyset pagination.

Memory is bounded by one batch. Pagination is by (updatedAt, _id), so documents that
share the same updatedAt (common after bulk writes) are neither skipped nor repeated at
batch boundaries, and each query is an index range scan rather than a growing skip().
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Iterator, List, Optional

from pymongo import MongoClient
from pymongo.errors import AutoReconnect, NetworkTimeout
from pymongo.database import Database

from ..entities import EntitySpec
from ..retry import with_retries

log = logging.getLogger(__name__)
_RETRYABLE = (AutoReconnect, NetworkTimeout)


def connect_mongo(uri: str, database: str) -> Database:
    # tz_aware: every datetime we see is an aware UTC value, never an ambiguous naive one.
    client = MongoClient(uri, tz_aware=True, tzinfo=timezone.utc, serverSelectionTimeoutMS=10_000)
    return client[database]


def build_query(spec: EntitySpec, since: Optional[datetime], until: datetime) -> dict:
    window: dict = {"$lte": until}
    if since is not None:
        window["$gt"] = since
    return {**spec.base_filter, "updatedAt": window}


def iter_batches(
    db: Database,
    spec: EntitySpec,
    *,
    since: Optional[datetime],
    until: datetime,
    batch_size: int,
) -> Iterator[List[dict]]:
    """Yield lists of at most batch_size documents with since < updatedAt <= until, oldest first."""
    collection = db[spec.collection]
    base = build_query(spec, since, until)
    last: Optional[tuple[Any, Any]] = None
    while True:
        query = base
        if last is not None:
            last_ts, last_id = last
            query = {"$and": [base, {"$or": [{"updatedAt": {"$gt": last_ts}}, {"updatedAt": last_ts, "_id": {"$gt": last_id}}]}]}

        def fetch() -> List[dict]:
            return list(
                collection.find(query, spec.projection).sort([("updatedAt", 1), ("_id", 1)]).limit(batch_size)
            )

        docs = with_retries(fetch, retry_on=_RETRYABLE, what=f"mongo fetch {spec.name}")
        if not docs:
            return
        yield docs
        last = (docs[-1]["updatedAt"], docs[-1]["_id"])
        if len(docs) < batch_size:
            return


def count_source(db: Database, spec: EntitySpec) -> dict:
    """Source-side numbers for data-quality checks."""
    collection = db[spec.collection]
    out = {
        "documents": collection.count_documents(spec.base_filter),
        "missing_updated_at": collection.count_documents({**spec.base_filter, "updatedAt": {"$exists": False}}),
    }
    if spec.child_field:
        agg = list(
            collection.aggregate(
                [
                    {"$match": spec.base_filter},
                    {"$group": {"_id": None, "n": {"$sum": {"$size": {"$ifNull": ["$" + spec.child_field, []]}}}}},
                ]
            )
        )
        out["child_rows"] = agg[0]["n"] if agg else 0
    return out


def iter_ids(db: Database, spec: EntitySpec, batch_size: int) -> Iterator[List[str]]:
    """Yield the _id of every document in scope (as hex strings), for hard-delete reconciliation."""
    collection = db[spec.collection]
    last = None
    while True:
        query = dict(spec.base_filter)
        if last is not None:
            query["_id"] = {"$gt": last}
        docs = with_retries(
            lambda: list(collection.find(query, {"_id": 1}).sort("_id", 1).limit(batch_size)),
            retry_on=_RETRYABLE,
            what=f"mongo ids {spec.name}",
        )
        if not docs:
            return
        yield [str(d["_id"]) for d in docs]
        last = docs[-1]["_id"]
        if len(docs) < batch_size:
            return
