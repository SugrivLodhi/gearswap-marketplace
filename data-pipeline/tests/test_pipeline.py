"""End-to-end orchestration: real MongoDB for the source, a fake warehouse for the destination."""
import csv
from datetime import timedelta

import pytest
from bson import ObjectId

from src.pipeline import run_pipeline
from tests.conftest import BASE, NOW
from tests.fakes import FakeWarehouse


def seed(db):
    """2 buyers, 1 seller, 1 product (2 variants), 3 orders (4 lines), 3 payments."""
    t = lambda m: BASE + timedelta(minutes=m)
    b1, b2, s1 = ObjectId(), ObjectId(), ObjectId()
    db.users.insert_many([
        {"_id": b1, "role": "BUYER", "email": "a@x.com", "password": "h", "city": "Pune", "updatedAt": t(1), "createdAt": t(1)},
        {"_id": b2, "role": "BUYER", "email": "b@x.com", "password": "h", "city": "Delhi", "updatedAt": t(2), "createdAt": t(2)},
        {"_id": s1, "role": "SELLER", "name": "Guitar Heaven", "updatedAt": t(3), "createdAt": t(3)},
        {"_id": ObjectId(), "role": "SUPER_ADMIN", "updatedAt": t(3)},
    ])
    v1, v2, p1 = ObjectId(), ObjectId(), ObjectId()
    db.products.insert_one({"_id": p1, "sellerId": s1, "name": "Strat", "category": "Guitars", "hsnCode": "92071000", "gstRate": 18, "updatedAt": t(4),
                            "variants": [{"_id": v1, "sku": "A", "price": 100, "stock": 5}, {"_id": v2, "sku": "B", "price": 120, "stock": 0}]})
    def item(v, q=1):
        return {"productId": p1, "sellerId": s1, "variantId": v, "variantSku": "A", "quantity": q, "price": 100, "taxableAmount": 100 * q, "gstRate": 18, "gstAmount": 18 * q, "totalAmount": 118 * q}
    orders = []
    for i, (buyer, status, items) in enumerate([(b1, "COMPLETED", [item(v1), item(v2)]), (b1, "PAID", [item(v1, 2)]), (b2, "CANCELLED", [item(v1)])]):
        oid = ObjectId()
        orders.append(oid)
        total = sum(x["taxableAmount"] + x["gstAmount"] for x in items)
        db.orders.insert_one({"_id": oid, "buyerId": buyer, "status": status, "taxableSubtotal": total / 1.18, "discount": 0, "totalGst": total - total / 1.18,
                              "grandTotal": total, "createdAt": t(10 + i), "updatedAt": t(10 + i), "items": items})
    for i, oid in enumerate(orders):
        db.payments.insert_one({"_id": ObjectId(), "orderId": oid, "buyerId": b1, "amount": 100, "status": "CAPTURED", "method": "UPI", "updatedAt": t(20 + i)})
    return {"orders": orders}


def run(settings, mdb, wh=None, **kw):
    kw.setdefault("now", NOW)
    return run_pipeline(settings, mdb, warehouse=wh, **kw)


def csv_rows(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def test_dry_run_writes_csvs_and_touches_nothing_else(settings, mdb, tmp_path):
    seed(mdb)
    out = tmp_path / "out"
    s = run(settings, mdb, mode="FULL", output_dir=out)
    assert s.ok and s.dry_run
    assert {e: st.extracted for e, st in s.entities.items()} == {"users": 3, "products": 1, "orders": 3, "payments": 3}  # admin excluded
    assert s.entities["orders"].written == {"ORDERS": 3, "ORDER_ITEMS": 4}
    users = csv_rows(next((s.output_dir / "USERS").glob("*.csv")))
    assert {r["ROLE"] for r in users} == {"BUYER", "SELLER"}
    blob = "".join(p.read_text(encoding="utf-8") for p in s.output_dir.rglob("*.csv"))
    assert "@" not in blob and "password" not in blob.lower()  # no email or credentials in any output
    assert s.entities["orders"].watermark == "2026-01-01 12:12:00.000"


def test_full_load_order_and_watermarks(settings, mdb):
    seed(mdb)
    wh = FakeWarehouse()
    s = run(settings, mdb, wh, mode="FULL", triggered_by="test")
    assert s.ok, s.error
    c = wh.calls
    assert c[:4] == ["ensure_objects", "find_active_run", "start_run:FULL:test", "get_watermarks"]
    # parents first; within an entity: load every RAW table, merge, then advance the watermark
    assert [x for x in c if x.startswith(("merge", "set_watermark"))] == [
        "merge:users", "set_watermark:users", "merge:products", "set_watermark:products",
        "merge:orders", "set_watermark:orders", "merge:payments", "set_watermark:payments"]
    assert c.index("load:ORDERS") < c.index("merge:orders") < c.index("set_watermark:orders")
    assert c[-2:] == ["record_quality", "finish_run"]
    assert wh.finished[0] == "SUCCESS"
    assert {k: len(v) for k, v in wh.staging.items()} == {"USERS": 3, "PRODUCTS": 1, "PRODUCT_VARIANTS": 2, "ORDERS": 3, "ORDER_ITEMS": 4, "PAYMENTS": 3}
    assert all(q.passed for q in wh.quality), [q for q in wh.quality if not q.passed]


def test_incremental_run_only_reads_what_changed(settings, mdb):
    ids = seed(mdb)
    wh = FakeWarehouse()
    run(settings, mdb, wh, mode="FULL")
    # nothing changed -> nothing extracted, no merge, no watermark movement
    wh.calls.clear()
    s = run(settings, mdb, wh)
    assert s.ok and all(st.extracted == 0 for st in s.entities.values())
    assert not any(x.startswith(("merge", "load", "set_watermark")) for x in wh.calls)

    # one order moves PAID -> SHIPPED
    mdb.orders.update_one({"_id": ids["orders"][1]}, {"$set": {"status": "SHIPPED", "updatedAt": BASE + timedelta(hours=5)}})
    wh.calls.clear()
    s = run(settings, mdb, wh)
    assert s.ok, s.error
    assert s.entities["orders"].extracted == 1 and s.entities["users"].extracted == 0
    assert wh.staging["ORDERS"][(str(ids["orders"][1]),)]["STATUS"] == "SHIPPED"
    assert len(wh.staging["ORDERS"]) == 3  # updated in place, not duplicated


def test_overlap_window_rereads_recent_rows_harmlessly(settings, mdb):
    from dataclasses import replace
    seed(mdb)
    wh = FakeWarehouse()
    st = replace(settings, overlap_seconds=3600)
    run(st, mdb, wh, mode="FULL")
    s = run(st, mdb, wh)  # everything is within an hour of the watermark
    assert s.entities["orders"].extracted == 3 and s.ok
    assert len(wh.staging["ORDERS"]) == 3  # idempotent: no duplicates


def test_failed_merge_does_not_advance_that_watermark_and_is_recorded(settings, mdb):
    seed(mdb)
    wh = FakeWarehouse(fail_merge="orders")
    s = run(settings, mdb, wh, mode="FULL")
    assert not s.ok and "simulated merge failure" in s.error
    assert set(wh.watermarks) == {"users", "products"}  # orders (and later payments) NOT advanced
    assert wh.finished[0] == "FAILED" and "simulated" in wh.finished[2]
    assert "set_watermark:orders" not in wh.calls and "merge:payments" not in wh.calls

    # next run (fixed) picks the orders up again from the old watermark
    wh.fail_merge = None
    s2 = run(settings, mdb, wh)
    assert s2.ok and s2.entities["orders"].extracted == 3


def test_load_failure_is_recorded_and_watermark_untouched(settings, mdb):
    seed(mdb)
    wh = FakeWarehouse(fail_load="PAYMENTS")
    s = run(settings, mdb, wh, mode="FULL")
    assert not s.ok and "payments" not in wh.watermarks and wh.finished[0] == "FAILED"


def test_second_run_is_refused_while_one_is_active(settings, mdb):
    seed(mdb)
    wh = FakeWarehouse(active_run="other-run")
    s = run(settings, mdb, wh, mode="FULL")
    assert not s.ok and "other-run" in s.error
    assert "start_run:FULL:cli" not in wh.calls and not wh.watermarks and not wh.raw


def test_bad_documents_are_rejected_counted_and_explained(settings, mdb):
    seed(mdb)
    mdb.orders.insert_one({"_id": ObjectId(), "buyerId": ObjectId(), "status": "WEIRD", "taxableSubtotal": 1, "totalGst": 0, "grandTotal": 1,
                           "updatedAt": BASE + timedelta(minutes=30), "items": [{"productId": ObjectId(), "sellerId": ObjectId(), "quantity": 1, "price": 1, "taxableAmount": 1, "gstAmount": 0}]})
    wh = FakeWarehouse()
    s = run(settings, mdb, wh, mode="FULL")
    o = s.entities["orders"]
    assert (o.extracted, o.rejected, o.written["ORDERS"]) == (4, 1, 3)
    assert s.rejects_file is not None
    assert "unknown status" in s.rejects_file.read_text(encoding="utf-8")
    # FULL mode: the gap between source and staging is exactly the rejects, so quality still passes
    assert s.ok, s.error


def test_quality_failure_marks_the_run_failed(settings, mdb):
    seed(mdb)
    wh = FakeWarehouse()
    wh.extra_scalars["HAVING COUNT(*) > 1"] = 2  # pretend duplicate keys exist in staging
    s = run(settings, mdb, wh, mode="FULL")
    assert not s.ok and "data quality checks failed" in s.error and "duplicate_keys" in s.error
    assert wh.finished[0] == "FAILED"
    assert any(not q.passed and q.name == "duplicate_keys" for q in wh.quality)


def test_source_vs_staging_mismatch_is_detected(settings, mdb):
    seed(mdb)
    wh = FakeWarehouse()
    run(settings, mdb, wh, mode="FULL")
    mdb.users.insert_one({"_id": ObjectId(), "role": "BUYER"})  # no updatedAt: invisible to incremental loads
    s = run(settings, mdb, wh)
    names = {(q.name, q.entity) for q in s.quality if not q.passed}
    assert ("missing_updated_at", "users") in names and ("source_vs_staging", "users") in names


def test_hard_deleted_users_are_reconciled(settings, mdb):
    seed(mdb)
    wh = FakeWarehouse()
    run(settings, mdb, wh, mode="FULL")
    victim = mdb.users.find_one({"role": "BUYER", "city": "Delhi"})["_id"]
    mdb.users.delete_one({"_id": victim})
    s = run(settings, mdb, wh, mode="FULL")
    assert s.entities["users"].marked_deleted == 1
    assert wh.deleted_marked["users"] == [(str(victim),)]
    assert "reconcile:orders" not in wh.calls  # only users/products have a delete story


def test_entity_subset_and_validation(settings, mdb):
    seed(mdb)
    s = run(settings, mdb, mode="FULL", entities=["payments", "users"])
    assert list(s.entities) == ["users", "payments"]  # always parents first
    with pytest.raises(ValueError):
        run(settings, mdb, entities=["nope"])
    with pytest.raises(ValueError):
        run(settings, mdb, mode="SOMETIMES")


# ---- Phase 4 ----------------------------------------------------------------------------------
def test_analytics_refresh_runs_after_all_merges_and_before_quality(settings, mdb):
    seed(mdb)
    wh = FakeWarehouse()
    s = run(settings, mdb, wh, mode="FULL")
    assert s.ok, s.error
    c = wh.calls
    assert c.index("merge:payments") < c.index("refresh_analytics") < c.index("record_quality")
    assert s.orders_refreshed == 3
    assert wh.finished[1]["_analytics"] == {"orders_refreshed": 3}
    assert {q.name for q in wh.quality} >= {"fact_vs_staging", "revenue_allocation_ties", "revenue_rules", "unknown_dimension_keys"}


def test_refresh_failure_fails_the_run_but_keeps_watermarks(settings, mdb):
    seed(mdb)
    wh = FakeWarehouse()
    wh.fail_refresh = True
    s = run(settings, mdb, wh, mode="FULL")
    assert not s.ok and "refresh failure" in s.error and wh.finished[0] == "FAILED"
    assert set(wh.watermarks) == {"users", "products", "orders", "payments"}  # STAGING is complete; only ANALYTICS failed
    wh.fail_refresh = False
    assert run(settings, mdb, wh).ok  # next run succeeds; nothing was lost


def test_analytics_quality_checks_flag_problems(settings, mdb):
    seed(mdb)
    for needle, name in [("revenue_allocation", "revenue_allocation_ties"), ("COLLECTED_AMOUNT < 0", "revenue_rules"), ("CUSTOMER_KEY = -1 OR", "unknown_dimension_keys")]:
        wh = FakeWarehouse()
        wh.extra_scalars[needle] = 3
        if name == "revenue_allocation_ties":
            wh.extra_scalars["ABS(o.COLLECTED_AMOUNT"] = 3
        s = run(settings, mdb, wh, mode="FULL")
        assert not s.ok and name in s.error, (name, s.error)
