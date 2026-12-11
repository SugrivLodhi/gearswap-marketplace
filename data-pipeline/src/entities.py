"""What we extract from MongoDB and where it lands. The single source of truth for both ends."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

ENTITIES: Tuple[str, ...] = ("users", "products", "orders", "payments")  # load order: parents first


@dataclass(frozen=True)
class EntitySpec:
    name: str
    collection: str
    base_filter: dict
    # Explicit allow-list: fields not listed here (email, password, ...) never leave MongoDB.
    projection: dict
    raw_tables: Tuple[str, ...]  # parent table first, then flattened child tables
    child_field: Optional[str] = None  # array field flattened into the second raw table


SPECS = {
    "users": EntitySpec(
        name="users",
        collection="users",
        # Customers and sellers only; platform admins are not analytics subjects.
        base_filter={"role": {"$in": ["BUYER", "SELLER"]}},
        projection={"role": 1, "name": 1, "city": 1, "state": 1, "country": 1, "isDeleted": 1, "createdAt": 1, "updatedAt": 1},
        raw_tables=("USERS",),
    ),
    "products": EntitySpec(
        name="products",
        collection="products",
        base_filter={},
        projection={
            "sellerId": 1, "name": 1, "category": 1, "hsnCode": 1, "gstRate": 1, "isDeleted": 1,
            "createdAt": 1, "updatedAt": 1, "variants._id": 1, "variants.sku": 1, "variants.price": 1, "variants.stock": 1,
        },
        raw_tables=("PRODUCTS", "PRODUCT_VARIANTS"),
        child_field="variants",
    ),
    "orders": EntitySpec(
        name="orders",
        collection="orders",
        base_filter={},
        projection={
            "buyerId": 1, "status": 1, "discountCode": 1, "taxableSubtotal": 1, "discount": 1, "totalGst": 1,
            "grandTotal": 1, "cancelledAt": 1, "createdAt": 1, "updatedAt": 1,
            "items.productId": 1, "items.sellerId": 1, "items.variantId": 1, "items.variantSku": 1,
            "items.quantity": 1, "items.price": 1, "items.taxableAmount": 1, "items.gstRate": 1, "items.gstAmount": 1,
            "items.totalAmount": 1,
        },
        raw_tables=("ORDERS", "ORDER_ITEMS"),
        child_field="items",
    ),
    "payments": EntitySpec(
        name="payments",
        collection="payments",
        base_filter={},
        projection={
            "orderId": 1, "buyerId": 1, "amount": 1, "currency": 1, "method": 1, "status": 1,
            "refundedAmount": 1, "createdAt": 1, "updatedAt": 1,
        },
        raw_tables=("PAYMENTS",),
    ),
}

# Business key of each RAW/STAGING table (used for MERGE and duplicate checks).
TABLE_KEYS = {
    "USERS": ("USER_ID",),
    "PRODUCTS": ("PRODUCT_ID",),
    "PRODUCT_VARIANTS": ("VARIANT_ID",),
    "ORDERS": ("ORDER_ID",),
    "ORDER_ITEMS": ("ORDER_ID", "LINE_NUMBER"),
    "PAYMENTS": ("PAYMENT_ID",),
}

# RAW table -> STAGING table
STAGING_TABLE = {t: "STG_" + t for t in TABLE_KEYS}
