"""Post-load data-quality checks. Results are stored in CONTROL.DATA_QUALITY_RESULTS.

  source_vs_staging   MongoDB document count == STAGING row count (+ rows rejected by this run)
  child_rows          flattened order lines / variants: source array total == STAGING rows
  raw_loaded          rows written to CSV == rows COPY reported == rows present in RAW for this run
  duplicate_keys      no business key appears twice in STAGING
  required_fields     business-critical columns are present and valid
  orphans             order lines and payments all point at an order that exists

A failed check marks the run FAILED so someone looks at it; data already merged is not rolled
back (re-running is safe, and the check details say what to investigate).
Counts can differ transiently if documents are written while the run is in progress.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..entities import SPECS, TABLE_KEYS


@dataclass
class CheckResult:
    name: str
    entity: Optional[str]
    source_count: Optional[int]
    target_count: Optional[int]
    passed: bool
    details: Dict[str, Any] = field(default_factory=dict)


def compare(name: str, entity: str, source: int, target: int, *, expected_gap: int = 0, **details: Any) -> CheckResult:
    """Pass when source - target == expected_gap (the rejects we know about)."""
    gap = source - target
    return CheckResult(name, entity, source, target, gap == expected_gap, {"gap": gap, "expected_gap": expected_gap, **details})


def must_be_zero(name: str, entity: str, bad: int, **details: Any) -> CheckResult:
    return CheckResult(name, entity, None, bad, bad == 0, details)


def run_quality_checks(
    wh: Any,
    run_id: str,
    entity_stats: Dict[str, Any],
    source_counts: Dict[str, dict],
    mode: str,
    analytics: bool = False,
) -> List[CheckResult]:
    """entity_stats[e] needs: .loaded (table->rows copied), .written (table->rows in CSV), .rejected (int)."""
    db = wh.db
    results: List[CheckResult] = []

    for entity, stats in entity_stats.items():
        spec = SPECS[entity]
        src = source_counts[entity]
        parent, *children = spec.raw_tables

        # Rows written to CSV == rows COPY loaded == rows in RAW for this batch
        for table in spec.raw_tables:
            written = stats.written.get(table, 0)
            loaded = stats.loaded.get(table, 0)
            in_raw = int(wh.scalar(f"SELECT COUNT(*) FROM {db}.RAW.{table} WHERE _BATCH_ID = %(r)s", {"r": run_id}) or 0)
            ok = written == loaded == in_raw
            results.append(CheckResult("raw_loaded", entity, written, in_raw, ok, {"table": table, "copied": loaded}))

        # Totals vs the source. Historic rejects (bad documents) show up as a gap by design.
        staged = wh.staging_row_count(parent)
        expected_gap = stats.rejected if mode == "FULL" else 0
        results.append(compare("source_vs_staging", entity, src["documents"], staged, expected_gap=expected_gap, table=parent, mode=mode))
        if src.get("missing_updated_at"):
            results.append(must_be_zero("missing_updated_at", entity, src["missing_updated_at"], note="documents invisible to incremental loads"))
        if children and "child_rows" in src:
            results.append(compare("child_rows", entity, src["child_rows"], wh.staging_row_count(children[0]), expected_gap=stats.rejected_children if mode == "FULL" else 0, table=children[0]))

        # Uniqueness of every business key in STAGING
        for table in spec.raw_tables:
            keys = ", ".join(TABLE_KEYS[table])
            dupes = int(wh.scalar(f"SELECT COUNT(*) FROM (SELECT {keys} FROM {db}.STAGING.STG_{table} GROUP BY {keys} HAVING COUNT(*) > 1)") or 0)
            results.append(must_be_zero("duplicate_keys", entity, dupes, table=table))

    # Required fields / valid values, only for entities touched by this run
    required = {
        "users": ("STG_USERS", "ROLE NOT IN ('BUYER', 'SELLER')"),
        "products": ("STG_PRODUCTS", "CATEGORY IS NULL OR SELLER_ID IS NULL"),
        "orders": ("STG_ORDERS", "STATUS NOT IN ('PENDING','PAID','SHIPPED','COMPLETED','CANCELLED') OR GRAND_TOTAL IS NULL OR GRAND_TOTAL < 0"),
        "payments": ("STG_PAYMENTS", "STATUS NOT IN ('CREATED','CAPTURED','FAILED','REFUNDED') OR AMOUNT IS NULL OR REFUNDED_AMOUNT > AMOUNT"),
    }
    for entity in entity_stats:
        table, predicate = required[entity]
        bad = int(wh.scalar(f"SELECT COUNT(*) FROM {db}.STAGING.{table} WHERE {predicate}") or 0)
        results.append(must_be_zero("required_fields", entity, bad, table=table))

    # Referential integrity between entities loaded in this run
    if "orders" in entity_stats:
        n = int(wh.scalar(f"SELECT COUNT(*) FROM {db}.STAGING.STG_ORDER_ITEMS i LEFT JOIN {db}.STAGING.STG_ORDERS o ON o.ORDER_ID = i.ORDER_ID WHERE o.ORDER_ID IS NULL") or 0)
        results.append(must_be_zero("orphans", "orders", n, child="STG_ORDER_ITEMS", parent="STG_ORDERS"))
    if "payments" in entity_stats:
        n = int(wh.scalar(f"SELECT COUNT(*) FROM {db}.STAGING.STG_PAYMENTS p LEFT JOIN {db}.STAGING.STG_ORDERS o ON o.ORDER_ID = p.ORDER_ID WHERE o.ORDER_ID IS NULL") or 0)
        results.append(must_be_zero("orphans", "payments", n, child="STG_PAYMENTS", parent="STG_ORDERS"))

    if analytics:
        results.extend(analytics_checks(wh))
    return results


def analytics_checks(wh: Any) -> List[CheckResult]:
    """Checks on the dimensional model. Each one guards a specific way the numbers could silently go wrong."""
    a = f"{wh.db}.ANALYTICS"
    s = f"{wh.db}.STAGING"
    num = lambda q: wh.scalar(q) or 0
    out: List[CheckResult] = []

    # Every staged order/line/payment made it into a fact (and nothing extra is left behind).
    for fact, stg in (("FACT_ORDERS", "STG_ORDERS"), ("FACT_ORDER_ITEMS", "STG_ORDER_ITEMS"), ("FACT_PAYMENTS", "STG_PAYMENTS")):
        out.append(compare("fact_vs_staging", "analytics", int(num(f"SELECT COUNT(*) FROM {s}.{stg}")), int(num(f"SELECT COUNT(*) FROM {a}.{fact}")), fact=fact))

    # Line-level revenue must add back to order-level revenue exactly (no allocation drift).
    drift = num(
        f"SELECT COUNT(*) FROM (SELECT o.ORDER_ID FROM {a}.FACT_ORDERS o "
        f"LEFT JOIN (SELECT ORDER_ID, SUM(COLLECTED_AMOUNT) AS C, SUM(COLLECTED_EX_GST) AS X FROM {a}.FACT_ORDER_ITEMS GROUP BY ORDER_ID) i "
        f"ON i.ORDER_ID = o.ORDER_ID WHERE o.ITEM_COUNT > 0 AND (ABS(o.COLLECTED_AMOUNT - COALESCE(i.C, 0)) > 0.005 "
        f"OR ABS(o.COLLECTED_EX_GST - COALESCE(i.X, 0)) > 0.005))"
    )
    out.append(must_be_zero("revenue_allocation_ties", "analytics", int(drift), note="order revenue vs sum of its lines"))

    # Revenue sanity: never negative, never above what the order was worth, cancelled orders carry none.
    bad = num(
        f"SELECT COUNT(*) FROM {a}.FACT_ORDERS WHERE COLLECTED_AMOUNT < 0 OR COLLECTED_EX_GST < 0 "
        f"OR COLLECTED_AMOUNT > ORDER_VALUE + 0.005 OR (IS_CANCELLED AND COLLECTED_AMOUNT <> 0)"
    )
    out.append(must_be_zero("revenue_rules", "analytics", int(bad), note="negative, over-collected, or cancelled-with-revenue orders"))

    # Facts that point at the 'unknown' member mean a dimension row was missing (late-arriving data).
    unknown = num(
        f"SELECT COUNT(*) FROM {a}.FACT_ORDER_ITEMS WHERE CUSTOMER_KEY = -1 OR PRODUCT_KEY = -1 OR SELLER_KEY = -1 OR VARIANT_KEY = -1"
    ) + num(f"SELECT COUNT(*) FROM {a}.FACT_ORDERS WHERE CUSTOMER_KEY = -1")
    out.append(must_be_zero("unknown_dimension_keys", "analytics", int(unknown), note="run --full once the missing dimension rows have loaded"))
    return out
