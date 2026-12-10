"""SQL generation for the RAW -> STAGING step. Pure string building, so it is unit-testable.

Why MERGE and QUALIFY:
  * RAW is append-only and may hold several versions of one record (e.g. an order loaded
    as PAID, later as COMPLETED), or the same version twice when the overlap window re-reads it.
  * The source of each MERGE keeps only the NEWEST version per key (QUALIFY ROW_NUMBER ... = 1),
    so a key never appears twice in the source (Snowflake rejects/behaves unpredictably on that).
  * WHEN MATCHED only updates when the incoming UPDATED_AT is >= the stored one, so a late-arriving
    old version can never overwrite newer data. Re-running a batch changes nothing: idempotent.
  * Derived fields are defined here, once, from the cleaned columns.
Statements take one bind parameter, %(run_id)s, so only rows loaded by this run are merged.
"""
from __future__ import annotations

from typing import Dict, List, Tuple

from ..entities import SPECS, STAGING_TABLE, TABLE_KEYS

# STAGING column -> SQL expression over the RAW row (alias r). Columns not listed copy RAW as-is.
_EXPR: Dict[str, Dict[str, str]] = {
    "USERS": {"ROLE": "UPPER(TRIM(r.ROLE))", "IS_DELETED": "COALESCE(r.IS_DELETED, FALSE)"},
    "PRODUCTS": {"IS_DELETED": "COALESCE(r.IS_DELETED, FALSE)"},
    "ORDERS": {
        "STATUS": "UPPER(TRIM(r.STATUS))",
        "IS_CANCELLED": "(UPPER(TRIM(r.STATUS)) = 'CANCELLED')",
    },
    "ORDER_ITEMS": {"LINE_TOTAL": "ROUND(COALESCE(r.TAXABLE_AMOUNT, 0) + COALESCE(r.GST_AMOUNT, 0), 2)"},
    "PAYMENTS": {
        "STATUS": "UPPER(TRIM(r.STATUS))",
        "REFUNDED_AMOUNT": "COALESCE(r.REFUNDED_AMOUNT, 0)",
        # Money actually kept: captured payments minus refunds; every other status collected nothing.
        "NET_COLLECTED_AMOUNT": (
            "CASE WHEN UPPER(TRIM(r.STATUS)) = 'CAPTURED' "
            "THEN GREATEST(COALESCE(r.AMOUNT, 0) - COALESCE(r.REFUNDED_AMOUNT, 0), 0) ELSE 0 END"
        ),
    },
}

# STAGING columns in table order, excluding the load stamp (_LOADED_AT is set by SQL).
STAGING_COLUMNS: Dict[str, Tuple[str, ...]] = {
    "USERS": ("USER_ID", "ROLE", "DISPLAY_NAME", "CITY", "STATE", "COUNTRY", "IS_DELETED", "CREATED_AT", "UPDATED_AT"),
    "PRODUCTS": ("PRODUCT_ID", "SELLER_ID", "NAME", "CATEGORY", "HSN_CODE", "GST_RATE", "IS_DELETED", "CREATED_AT", "UPDATED_AT"),
    "PRODUCT_VARIANTS": ("VARIANT_ID", "PRODUCT_ID", "SKU", "PRICE", "STOCK", "UPDATED_AT"),
    "ORDERS": ("ORDER_ID", "BUYER_ID", "STATUS", "IS_CANCELLED", "DISCOUNT_CODE", "TAXABLE_SUBTOTAL", "DISCOUNT", "TOTAL_GST", "GRAND_TOTAL", "CANCELLED_AT", "CREATED_AT", "UPDATED_AT"),
    "ORDER_ITEMS": ("ORDER_ID", "LINE_NUMBER", "PRODUCT_ID", "SELLER_ID", "VARIANT_ID", "SKU", "QUANTITY", "UNIT_PRICE", "TAXABLE_AMOUNT", "GST_RATE", "GST_AMOUNT", "LINE_TOTAL", "UPDATED_AT"),
    "PAYMENTS": ("PAYMENT_ID", "ORDER_ID", "BUYER_ID", "AMOUNT", "CURRENCY", "METHOD", "STATUS", "REFUNDED_AMOUNT", "NET_COLLECTED_AMOUNT", "CREATED_AT", "UPDATED_AT"),
}


def merge_statement(db: str, raw_table: str) -> str:
    """MERGE this run's RAW rows into the matching STAGING table."""
    stg = STAGING_TABLE[raw_table]
    keys = TABLE_KEYS[raw_table]
    cols = STAGING_COLUMNS[raw_table]
    expr = _EXPR.get(raw_table, {})
    select_list = ",\n        ".join(f"{expr.get(c, 'r.' + c)} AS {c}" for c in cols)
    partition = ", ".join(f"r.{k}" for k in keys)
    on = " AND ".join(f"t.{k} = s.{k}" for k in keys)
    updatable = [c for c in cols if c not in keys]
    set_clause = ",\n        ".join([f"t.{c} = s.{c}" for c in updatable] + ["t._LOADED_AT = SYSDATE()"])
    insert_cols = ", ".join(cols)
    insert_vals = ", ".join(f"s.{c}" for c in cols)
    return (
        f"MERGE INTO {db}.STAGING.{stg} t\n"
        f"USING (\n"
        f"    SELECT\n        {select_list}\n"
        f"    FROM {db}.RAW.{raw_table} r\n"
        f"    WHERE r._BATCH_ID = %(run_id)s\n"
        f"    QUALIFY ROW_NUMBER() OVER (PARTITION BY {partition} ORDER BY r.UPDATED_AT DESC, r._LOADED_AT DESC) = 1\n"
        f") s ON {on}\n"
        f"WHEN MATCHED AND s.UPDATED_AT >= t.UPDATED_AT THEN UPDATE SET\n        {set_clause}\n"
        f"WHEN NOT MATCHED THEN INSERT ({insert_cols}, _LOADED_AT)\n"
        f"    VALUES ({insert_vals}, SYSDATE())"
    )


def prune_children_statement(db: str, raw_table: str) -> str:
    """Remove STAGING child rows (order lines, variants) that disappeared from a re-loaded parent."""
    stg = STAGING_TABLE[raw_table]
    parent_key = "ORDER_ID" if raw_table == "ORDER_ITEMS" else "PRODUCT_ID"
    keys = TABLE_KEYS[raw_table]
    same_row = " AND ".join(f"r.{k} = t.{k}" for k in keys)
    return (
        f"DELETE FROM {db}.STAGING.{stg} t\n"
        f"WHERE t.{parent_key} IN (SELECT {parent_key} FROM {db}.RAW.{raw_table} WHERE _BATCH_ID = %(run_id)s)\n"
        f"  AND NOT EXISTS (\n"
        f"      SELECT 1 FROM {db}.RAW.{raw_table} r\n"
        f"      WHERE r._BATCH_ID = %(run_id)s AND {same_row}\n"
        f"  )"
    )


def statements_for_entity(db: str, entity: str) -> List[Tuple[str, str]]:
    """(label, SQL) pairs to run, in order, for one entity after its RAW tables are loaded."""
    out: List[Tuple[str, str]] = []
    for raw in SPECS[entity].raw_tables:
        out.append((f"merge {raw}", merge_statement(db, raw)))
        if raw in ("ORDER_ITEMS", "PRODUCT_VARIANTS"):
            out.append((f"prune {raw}", prune_children_statement(db, raw)))
    return out
