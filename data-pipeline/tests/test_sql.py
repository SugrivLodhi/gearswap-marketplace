"""The pipeline's column lists and MERGE SQL must agree with the table DDL from Phase 2."""
import re
from pathlib import Path

from src.entities import SPECS, STAGING_TABLE, TABLE_KEYS
from src.load import sql
from src.transform import TABLE_COLUMNS

DDL_DIR = Path(__file__).resolve().parents[2] / "snowflake" / "sql" / "tables"


def ddl_columns(file: str) -> dict:
    text = (DDL_DIR / file).read_text(encoding="utf-8")
    tables = {}
    for name, body in re.findall(r"CREATE TABLE IF NOT EXISTS (\w+) \((.*?)\n\);", text, flags=re.S):
        cols = []
        for line in body.splitlines():
            line = line.split("--")[0].strip()
            if not line or line.upper().startswith("CONSTRAINT"):
                continue
            cols.append(line.split()[0])
        tables[name] = cols
    return tables


def test_raw_csv_columns_match_raw_ddl():
    raw = ddl_columns("01_raw.sql")
    assert set(raw) == set(TABLE_COLUMNS)
    for table, cols in raw.items():
        assert cols[-1] == "_LOADED_AT"  # defaulted by SQL, so not in the CSV
        assert tuple(cols[:-1]) == TABLE_COLUMNS[table], table


def test_staging_columns_match_staging_ddl():
    stg = ddl_columns("02_staging.sql")
    for raw_table, cols in sql.STAGING_COLUMNS.items():
        ddl = stg[STAGING_TABLE[raw_table]]
        assert ddl[-1] == "_LOADED_AT"
        assert tuple(ddl[:-1]) == cols, raw_table


def test_primary_keys_match_ddl():
    text = (DDL_DIR / "02_staging.sql").read_text(encoding="utf-8")
    for raw_table, keys in TABLE_KEYS.items():
        m = re.search(rf"PRIMARY KEY \(([^)]*)\)", text.split(f"STG_{raw_table} (")[1].split(");")[0])
        assert tuple(x.strip() for x in m.group(1).split(",")) == keys


def test_merge_statement_is_idempotent_by_construction():
    s = sql.merge_statement("DB", "ORDERS")
    assert "MERGE INTO DB.STAGING.STG_ORDERS t" in s
    assert "WHERE r._BATCH_ID = %(run_id)s" in s  # only this run's rows
    assert "QUALIFY ROW_NUMBER() OVER (PARTITION BY r.ORDER_ID ORDER BY r.UPDATED_AT DESC" in s  # one version per key
    assert "WHEN MATCHED AND s.UPDATED_AT >= t.UPDATED_AT" in s  # old data never overwrites new
    assert "t.ORDER_ID = s.ORDER_ID" in s
    assert "(UPPER(TRIM(r.STATUS)) = 'CANCELLED') AS IS_CANCELLED" in s
    assert "{" not in s and "}" not in s


def test_composite_key_and_derived_fields():
    s = sql.merge_statement("DB", "ORDER_ITEMS")
    assert "t.ORDER_ID = s.ORDER_ID AND t.LINE_NUMBER = s.LINE_NUMBER" in s
    assert "PARTITION BY r.ORDER_ID, r.LINE_NUMBER" in s
    assert "ROUND(COALESCE(r.TAXABLE_AMOUNT, 0) + COALESCE(r.GST_AMOUNT, 0), 2) AS LINE_TOTAL" in s
    p = sql.merge_statement("DB", "PAYMENTS")
    # only CAPTURED payments count as collected, net of refunds, never negative
    assert "CASE WHEN UPPER(TRIM(r.STATUS)) = 'CAPTURED' THEN GREATEST(COALESCE(r.AMOUNT, 0) - COALESCE(r.REFUNDED_AMOUNT, 0), 0) ELSE 0 END AS NET_COLLECTED_AMOUNT" in p


def test_keys_are_never_updated_in_the_matched_branch():
    s = sql.merge_statement("DB", "ORDER_ITEMS")
    update = s.split("THEN UPDATE SET")[1].split("WHEN NOT MATCHED")[0]
    assert "t.ORDER_ID =" not in update and "t.LINE_NUMBER =" not in update


def test_entity_statement_plan():
    assert [l for l, _ in sql.statements_for_entity("DB", "orders")] == ["merge ORDERS", "merge ORDER_ITEMS", "prune ORDER_ITEMS"]
    assert [l for l, _ in sql.statements_for_entity("DB", "products")] == ["merge PRODUCTS", "merge PRODUCT_VARIANTS", "prune PRODUCT_VARIANTS"]
    assert [l for l, _ in sql.statements_for_entity("DB", "payments")] == ["merge PAYMENTS"]
    for entity in SPECS:
        for _, stmt in sql.statements_for_entity("DB", entity):
            assert stmt.count("%(run_id)s") >= 1
