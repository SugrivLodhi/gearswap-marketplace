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

    return results
