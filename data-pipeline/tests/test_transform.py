from datetime import datetime, timezone

from bson import ObjectId

from src.transform import TABLE_COLUMNS, dedupe, transform_doc

T = datetime(2026, 1, 5, 9, 0, 0, tzinfo=timezone.utc)


def user(**kw):
    return {"_id": ObjectId(), "role": "BUYER", "name": "Asha Verma", "email": "asha@example.com", "city": "Pune",
            "state": "Maharashtra", "country": "India", "createdAt": T, "updatedAt": T, **kw}


def order(**kw):
    item = {"productId": ObjectId(), "sellerId": ObjectId(), "variantId": ObjectId(), "variantSku": "S-1",
            "quantity": 2, "price": 100, "taxableAmount": 200, "gstRate": 18, "gstAmount": 36}
    return {"_id": ObjectId(), "buyerId": ObjectId(), "status": " paid ", "taxableSubtotal": 200, "discount": 0,
            "totalGst": 36, "grandTotal": 236, "createdAt": T, "updatedAt": T, "items": [item], **kw}


def test_every_row_matches_the_declared_columns():
    docs = {
        "users": user(),
        "products": {"_id": ObjectId(), "sellerId": ObjectId(), "name": "Strat", "category": " Guitars ", "hsnCode": "92071000",
                     "gstRate": 18, "updatedAt": T, "variants": [{"_id": ObjectId(), "sku": "A", "price": 10, "stock": 3}]},
        "orders": order(),
        "payments": {"_id": ObjectId(), "orderId": ObjectId(), "buyerId": ObjectId(), "amount": 236, "status": "captured", "updatedAt": T},
    }
    for entity, doc in docs.items():
        rows, reject = transform_doc(entity, doc, "run1")
        assert reject is None, reject
        for table, trs in rows.items():
            assert trs
            for r in trs:
                assert tuple(r) == TABLE_COLUMNS[table]  # same names, same order as the CSV header
                assert r["_BATCH_ID"] == "run1"


def test_user_pii_never_reaches_rows():
    rows, _ = transform_doc("users", user(), "r")
    row = rows["USERS"][0]
    assert row["DISPLAY_NAME"] is None  # buyer name dropped
    assert "asha@example.com" not in repr(rows) and "Asha" not in repr(rows)
    seller, _ = transform_doc("users", user(role="SELLER", name="Guitar Heaven"), "r")
    assert seller["USERS"][0]["DISPLAY_NAME"] == "Guitar Heaven"  # business names are kept


def test_user_roles_and_defaults():
    _, rej = transform_doc("users", user(role="SUPER_ADMIN"), "r")
    assert rej and "role" in rej.reason
    rows, _ = transform_doc("users", user(country=None, isDeleted=None), "r")
    assert rows["USERS"][0]["COUNTRY"] is None and rows["USERS"][0]["IS_DELETED"] is False


def test_order_is_flattened_and_standardized():
    doc = order()
    rows, rej = transform_doc("orders", doc, "r")
    assert rej is None
    o = rows["ORDERS"][0]
    assert o["STATUS"] == "PAID" and o["GRAND_TOTAL"] == "236.00" and o["DISCOUNT"] == "0.00"
    assert o["UPDATED_AT"] == "2026-01-05 09:00:00.000"
    item = rows["ORDER_ITEMS"][0]
    assert item["LINE_NUMBER"] == 1 and item["QUANTITY"] == 2 and item["ORDER_ID"] == o["ORDER_ID"]


def test_bad_documents_are_rejected_whole_with_a_reason():
    cases = [
        (order(status="WEIRD"), "status"),
        (order(items=[]), "no items"),
        (order(grandTotal=-5), "range"),
        (order(updatedAt=None), "updatedAt"),
        (order(buyerId="nope"), "ObjectId"),
        (order(items=[{"productId": ObjectId(), "sellerId": ObjectId(), "quantity": 0, "price": 1, "taxableAmount": 1, "gstAmount": 0}]), "item 1"),
    ]
    for doc, fragment in cases:
        rows, rej = transform_doc("orders", doc, "r")
        assert rows is None and rej is not None and fragment in rej.reason, (fragment, rej)
        assert rej.source_id == str(doc["_id"])


def test_payment_rules():
    base = {"_id": ObjectId(), "orderId": ObjectId(), "buyerId": ObjectId(), "amount": 100, "status": "CAPTURED", "updatedAt": T}
    rows, _ = transform_doc("payments", base, "r")
    assert rows["PAYMENTS"][0]["METHOD"] == "UNKNOWN" and rows["PAYMENTS"][0]["REFUNDED_AMOUNT"] == "0.00"
    _, rej = transform_doc("payments", {**base, "refundedAmount": 150}, "r")
    assert rej and "exceeds" in rej.reason
    rows, _ = transform_doc("payments", {**base, "method": "bitcoin"}, "r")
    assert rows["PAYMENTS"][0]["METHOD"] == "UNKNOWN"


def test_product_category_default_and_hsn_validation():
    v = [{"_id": ObjectId(), "sku": "A", "price": 5, "stock": 0}]
    doc = {"_id": ObjectId(), "sellerId": ObjectId(), "updatedAt": T, "variants": v, "hsnCode": "12"}
    rows, _ = transform_doc("products", doc, "r")
    assert rows["PRODUCTS"][0]["CATEGORY"] == "Uncategorized" and rows["PRODUCTS"][0]["HSN_CODE"] is None
    _, rej = transform_doc("products", {**doc, "variants": [{"_id": ObjectId(), "sku": "A", "price": 5, "stock": -1}]}, "r")
    assert rej and "variant 1" in rej.reason
    _, rej = transform_doc("products", {**doc, "variants": []}, "r")
    assert rej


def test_dedupe_keeps_newest_version_per_key():
    rows = [
        {"ORDER_ID": "a", "UPDATED_AT": "2026-01-01 00:00:00.000", "STATUS": "PAID"},
        {"ORDER_ID": "a", "UPDATED_AT": "2026-01-02 00:00:00.000", "STATUS": "COMPLETED"},
        {"ORDER_ID": "b", "UPDATED_AT": "2026-01-01 00:00:00.000", "STATUS": "PAID"},
        {"ORDER_ID": "a", "UPDATED_AT": "2026-01-01 12:00:00.000", "STATUS": "SHIPPED"},
    ]
    out = {r["ORDER_ID"]: r["STATUS"] for r in dedupe(rows, ("ORDER_ID",))}
    assert out == {"a": "COMPLETED", "b": "PAID"}
