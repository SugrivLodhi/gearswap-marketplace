"""Extraction against a real MongoDB (skipped if none is reachable)."""
from datetime import datetime, timedelta, timezone

from bson import ObjectId

from src.entities import SPECS
from src.extract import count_source, iter_batches, iter_ids

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
FAR = datetime(2030, 1, 1, tzinfo=timezone.utc)


def put_users(db, stamps, role="BUYER"):
    docs = [{"_id": ObjectId(), "role": role, "email": f"u{i}@x.com", "password": "hash", "name": "N", "updatedAt": t, "createdAt": t}
            for i, t in enumerate(stamps)]
    db.users.insert_many(docs)
    return docs


def collect(db, since=None, until=FAR, size=3):
    return [d for batch in iter_batches(db, SPECS["users"], since=since, until=until, batch_size=size) for d in batch]


def test_ties_across_batch_boundaries_are_neither_skipped_nor_repeated(mdb):
    # 10 documents share one updatedAt: with batch size 3 the boundary falls inside the tie.
    docs = put_users(mdb, [T0] * 10 + [T0 + timedelta(seconds=5)] * 4)
    got = collect(mdb, size=3)
    assert len(got) == 14
    assert {d["_id"] for d in got} == {d["_id"] for d in docs}
    assert [d["updatedAt"] for d in got] == sorted(d["updatedAt"] for d in got)  # oldest first


def test_batches_are_bounded(mdb):
    put_users(mdb, [T0 + timedelta(seconds=i) for i in range(10)])
    sizes = [len(b) for b in iter_batches(mdb, SPECS["users"], since=None, until=FAR, batch_size=4)]
    assert sizes == [4, 4, 2]


def test_window_is_exclusive_start_inclusive_end(mdb):
    docs = put_users(mdb, [T0 + timedelta(seconds=i) for i in range(5)])
    got = collect(mdb, since=docs[1]["updatedAt"], until=docs[3]["updatedAt"])
    assert [d["_id"] for d in got] == [docs[2]["_id"], docs[3]["_id"]]


def test_empty_result_yields_nothing(mdb):
    assert collect(mdb) == []


def test_pii_is_never_requested_from_mongodb(mdb):
    put_users(mdb, [T0])
    doc = collect(mdb)[0]
    assert "email" not in doc and "password" not in doc  # projection allow-list, not filtering afterwards
    assert set(doc) <= {"_id", "role", "name", "city", "state", "country", "isDeleted", "createdAt", "updatedAt"}


def test_admins_are_out_of_scope(mdb):
    put_users(mdb, [T0], role="SUPER_ADMIN")
    put_users(mdb, [T0], role="SELLER")
    assert [d["role"] for d in collect(mdb)] == ["SELLER"]


def test_timestamps_come_back_timezone_aware(mdb):
    put_users(mdb, [T0])
    assert collect(mdb)[0]["updatedAt"].tzinfo is not None


def test_source_counts_and_ids(mdb):
    put_users(mdb, [T0, T0, T0])
    mdb.users.insert_one({"_id": ObjectId(), "role": "BUYER"})  # no updatedAt: invisible to incremental loads
    c = count_source(mdb, SPECS["users"])
    assert c == {"documents": 4, "missing_updated_at": 1}
    ids = [i for chunk in iter_ids(mdb, SPECS["users"], 2) for i in chunk]
    assert len(ids) == 4 and len(set(ids)) == 4

    mdb.orders.insert_many([{"_id": ObjectId(), "updatedAt": T0, "items": [{}, {}]}, {"_id": ObjectId(), "updatedAt": T0, "items": [{}]}])
    assert count_source(mdb, SPECS["orders"])["child_rows"] == 3
