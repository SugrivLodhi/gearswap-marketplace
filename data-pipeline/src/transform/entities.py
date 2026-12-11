"""Validate and flatten MongoDB documents into rows for the RAW tables.

A document that fails validation is REJECTED whole (with a reason) rather than loaded
half-broken: partial orders would silently distort revenue. Rejects are counted, logged,
and written to a rejects file; they are never sent to Snowflake.

Derived fields (is_cancelled, line_total, net_collected_amount) are computed set-based
in the STAGING MERGE (see load/sql.py), so there is one definition, next to the data.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from . import normalize as n

ORDER_STATUSES = {"PENDING", "PAID", "SHIPPED", "COMPLETED", "CANCELLED"}
PAYMENT_STATUSES = {"CREATED", "CAPTURED", "FAILED", "REFUNDED"}
PAYMENT_METHODS = {"UPI", "CARD", "NETBANKING", "WALLET", "COD", "UNKNOWN"}

# CSV column order for each RAW table (must equal the table DDL minus _LOADED_AT; tests enforce it).
TABLE_COLUMNS: Dict[str, Tuple[str, ...]] = {
    "USERS": ("USER_ID", "ROLE", "DISPLAY_NAME", "CITY", "STATE", "COUNTRY", "IS_DELETED", "CREATED_AT", "UPDATED_AT", "_BATCH_ID"),
    "PRODUCTS": ("PRODUCT_ID", "SELLER_ID", "NAME", "CATEGORY", "HSN_CODE", "GST_RATE", "IS_DELETED", "CREATED_AT", "UPDATED_AT", "_BATCH_ID"),
    "PRODUCT_VARIANTS": ("VARIANT_ID", "PRODUCT_ID", "SKU", "PRICE", "STOCK", "UPDATED_AT", "_BATCH_ID"),
    "ORDERS": ("ORDER_ID", "BUYER_ID", "STATUS", "DISCOUNT_CODE", "TAXABLE_SUBTOTAL", "DISCOUNT", "TOTAL_GST", "GRAND_TOTAL", "CANCELLED_AT", "CREATED_AT", "UPDATED_AT", "_BATCH_ID"),
    "ORDER_ITEMS": ("ORDER_ID", "LINE_NUMBER", "PRODUCT_ID", "SELLER_ID", "VARIANT_ID", "SKU", "QUANTITY", "UNIT_PRICE", "TAXABLE_AMOUNT", "GST_RATE", "GST_AMOUNT", "TOTAL_AMOUNT", "UPDATED_AT", "_BATCH_ID"),
    "PAYMENTS": ("PAYMENT_ID", "ORDER_ID", "BUYER_ID", "AMOUNT", "CURRENCY", "METHOD", "STATUS", "REFUNDED_AMOUNT", "CREATED_AT", "UPDATED_AT", "_BATCH_ID"),
}

Rows = Dict[str, List[dict]]


@dataclass(frozen=True)
class Reject:
    entity: str
    source_id: str
    reason: str


def _required(value, what: str):
    if value is None:
        raise ValueError(f"{what} is missing")
    return value


def _user(doc: dict, batch: str) -> Rows:
    role = n.text(doc.get("role"), 20, upper=True)
    if role not in {"BUYER", "SELLER"}:
        raise ValueError(f"unsupported role {role!r}")
    return {
        "USERS": [
            {
                "USER_ID": n.oid(doc["_id"]),
                "ROLE": role,
                # Sellers are businesses; a buyer's name is personal data and is dropped here.
                "DISPLAY_NAME": n.text(doc.get("name"), 200) if role == "SELLER" else None,
                "CITY": n.text(doc.get("city"), 100),
                "STATE": n.text(doc.get("state"), 100),
                "COUNTRY": n.text(doc.get("country"), 100),
                "IS_DELETED": n.boolean(doc.get("isDeleted")),
                "CREATED_AT": n.utc_timestamp(doc.get("createdAt")),
                "UPDATED_AT": n.utc_timestamp(_required(doc.get("updatedAt"), "updatedAt")),
                "_BATCH_ID": batch,
            }
        ]
    }


def _product(doc: dict, batch: str) -> Rows:
    pid = n.oid(doc["_id"])
    updated = n.utc_timestamp(_required(doc.get("updatedAt"), "updatedAt"))
    hsn = n.text(doc.get("hsnCode"), 8)
    variants = doc.get("variants") or []
    if not variants:
        raise ValueError("product has no variants")
    rows = {
        "PRODUCTS": [
            {
                "PRODUCT_ID": pid,
                "SELLER_ID": n.oid(_required(doc.get("sellerId"), "sellerId")),
                "NAME": n.text(doc.get("name"), 500),
                "CATEGORY": n.text(doc.get("category"), 200) or "Uncategorized",
                "HSN_CODE": hsn if hsn and hsn.isdigit() and len(hsn) in (4, 6, 8) else None,
                "GST_RATE": n.rate(doc.get("gstRate")),
                "IS_DELETED": n.boolean(doc.get("isDeleted")),
                "CREATED_AT": n.utc_timestamp(doc.get("createdAt")),
                "UPDATED_AT": updated,
                "_BATCH_ID": batch,
            }
        ],
        "PRODUCT_VARIANTS": [],
    }
    for i, v in enumerate(variants, start=1):
        try:
            rows["PRODUCT_VARIANTS"].append(
                {
                    "VARIANT_ID": n.oid(v.get("_id")),
                    "PRODUCT_ID": pid,
                    "SKU": n.text(v.get("sku"), 100),
                    "PRICE": n.money(_required(v.get("price"), "price")),
                    "STOCK": n.integer(_required(v.get("stock"), "stock")),
                    "UPDATED_AT": updated,
                    "_BATCH_ID": batch,
                }
            )
        except ValueError as exc:
            raise ValueError(f"variant {i}: {exc}") from None
    return rows


def _order(doc: dict, batch: str) -> Rows:
    oid_ = n.oid(doc["_id"])
    updated = n.utc_timestamp(_required(doc.get("updatedAt"), "updatedAt"))
    status = n.text(doc.get("status"), 20, upper=True)
    if status not in ORDER_STATUSES:
        raise ValueError(f"unknown status {status!r}")
    items = doc.get("items") or []
    if not items:
        raise ValueError("order has no items")
    rows = {
        "ORDERS": [
            {
                "ORDER_ID": oid_,
                "BUYER_ID": n.oid(_required(doc.get("buyerId"), "buyerId")),
                "STATUS": status,
                "DISCOUNT_CODE": n.text(doc.get("discountCode"), 50, upper=True),
                "TAXABLE_SUBTOTAL": n.money(_required(doc.get("taxableSubtotal"), "taxableSubtotal")),
                "DISCOUNT": n.money(doc.get("discount") if doc.get("discount") is not None else 0),
                "TOTAL_GST": n.money(_required(doc.get("totalGst"), "totalGst")),
                "GRAND_TOTAL": n.money(_required(doc.get("grandTotal"), "grandTotal")),
                "CANCELLED_AT": n.utc_timestamp(doc.get("cancelledAt")),
                "CREATED_AT": n.utc_timestamp(doc.get("createdAt")),
                "UPDATED_AT": updated,
                "_BATCH_ID": batch,
            }
        ],
        "ORDER_ITEMS": [],
    }
    for line, it in enumerate(items, start=1):
        try:
            rows["ORDER_ITEMS"].append(
                {
                    "ORDER_ID": oid_,
                    "LINE_NUMBER": line,
                    "PRODUCT_ID": n.oid(it.get("productId")),
                    "SELLER_ID": n.oid(it.get("sellerId")),
                    "VARIANT_ID": n.oid(it["variantId"]) if it.get("variantId") is not None else None,
                    "SKU": n.text(it.get("variantSku"), 100),
                    "QUANTITY": n.integer(it.get("quantity"), minimum=1),
                    "UNIT_PRICE": n.money(_required(it.get("price"), "price")),
                    "TAXABLE_AMOUNT": n.money(_required(it.get("taxableAmount"), "taxableAmount")),
                    "GST_RATE": n.rate(it.get("gstRate")),
                    "GST_AMOUNT": n.money(_required(it.get("gstAmount"), "gstAmount")),
                    "TOTAL_AMOUNT": n.money(it.get("totalAmount")),
                    "UPDATED_AT": updated,
                    "_BATCH_ID": batch,
                }
            )
        except ValueError as exc:
            raise ValueError(f"item {line}: {exc}") from None
    return rows


def _payment(doc: dict, batch: str) -> Rows:
    status = n.text(doc.get("status"), 20, upper=True)
    if status not in PAYMENT_STATUSES:
        raise ValueError(f"unknown status {status!r}")
    amount = n.money(_required(doc.get("amount"), "amount"))
    refunded = n.money(doc.get("refundedAmount") if doc.get("refundedAmount") is not None else 0)
    if float(refunded) > float(amount):
        raise ValueError("refundedAmount exceeds amount")
    method = n.text(doc.get("method"), 20, upper=True) or "UNKNOWN"
    return {
        "PAYMENTS": [
            {
                "PAYMENT_ID": n.oid(doc["_id"]),
                "ORDER_ID": n.oid(_required(doc.get("orderId"), "orderId")),
                "BUYER_ID": n.oid(_required(doc.get("buyerId"), "buyerId")),
                "AMOUNT": amount,
                "CURRENCY": n.text(doc.get("currency"), 3, upper=True) or "INR",
                "METHOD": method if method in PAYMENT_METHODS else "UNKNOWN",
                "STATUS": status,
                "REFUNDED_AMOUNT": refunded,
                "CREATED_AT": n.utc_timestamp(doc.get("createdAt")),
                "UPDATED_AT": n.utc_timestamp(_required(doc.get("updatedAt"), "updatedAt")),
                "_BATCH_ID": batch,
            }
        ]
    }


_TRANSFORMS = {"users": _user, "products": _product, "orders": _order, "payments": _payment}


def transform_doc(entity: str, doc: dict, batch_id: str) -> Tuple[Optional[Rows], Optional[Reject]]:
    """Return (rows, None) for a valid document or (None, Reject) for an invalid one."""
    source_id = str(doc.get("_id"))
    try:
        return _TRANSFORMS[entity](doc, batch_id), None
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        return None, Reject(entity, source_id, str(exc)[:300])


def dedupe(rows: List[dict], key_cols: Tuple[str, ...]) -> List[dict]:
    """Keep one row per business key: the one with the newest UPDATED_AT (later wins on ties)."""
    best: Dict[tuple, dict] = {}
    for row in rows:
        key = tuple(row[c] for c in key_cols)
        cur = best.get(key)
        if cur is None or row["UPDATED_AT"] >= cur["UPDATED_AT"]:
            best[key] = row
    return list(best.values())
