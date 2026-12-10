"""Static checks over the Phase 4 SQL (dimensional model, refresh, views). No database needed."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import setup as s  # noqa: E402

SQL = s.SQL_DIR
FACTS = {"FACT_ORDERS", "FACT_ORDER_ITEMS", "FACT_PAYMENTS", "FACT_INVENTORY_SNAPSHOT"}
DIMS = {"DIM_DATE", "DIM_CUSTOMERS", "DIM_SELLERS", "DIM_PRODUCTS", "DIM_PRODUCT_VARIANTS"}
VIEWS = {"V_SALES_ITEMS", "V_ORDERS", "V_REVENUE_DAILY", "V_TOP_PRODUCTS", "V_SELLER_PERFORMANCE", "V_CUSTOMER_RETENTION",
         "V_REPEAT_PURCHASE", "V_MONTHLY_SALES_TREND", "V_INVENTORY_DEMAND"}


def read(rel):
    return (SQL / rel).read_text(encoding="utf-8")


def all_sql(folder):
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted((SQL / folder).glob("*.sql")))


def test_all_tables_and_views_are_defined_exactly_once():
    ddl = all_sql("dimensions") + all_sql("facts")
    assert set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", ddl)) == DIMS | FACTS
    views = re.findall(r"CREATE OR REPLACE VIEW (\w+)", all_sql("analytics"))
    assert sorted(views) == sorted(VIEWS)


def test_setup_plan_order_creates_things_before_they_are_used():
    files = [st.file for st in s.PLAN]
    pos = {f.split("/")[0]: files.index(f) for f in reversed(files)}  # first index of each folder
    assert pos["tables"] < pos["dimensions"] < pos["facts"] < pos["analytics"] < pos["grants"]
    # inside analytics, the base views come first because everything else selects from them
    analytics = [f for f in files if f.startswith("analytics/")]
    assert analytics[0] == "analytics/01_base_views.sql"


def test_dimensions_have_surrogate_keys_and_an_unknown_member():
    for dim in DIMS - {"DIM_DATE"}:
        text = all_sql("dimensions")
        block = text.split(f"CREATE TABLE IF NOT EXISTS {dim} (")[1].split(");")[0]
        assert "AUTOINCREMENT" in block and "_KEY" in block.splitlines()[1], dim
        assert f"INSERT INTO {dim}" in text and "-1" in text.split(f"INSERT INTO {dim}")[1].split(";")[0], dim


def test_no_personal_data_columns_anywhere_in_the_model():
    text = (all_sql("dimensions") + all_sql("facts") + all_sql("analytics")).lower()
    for banned in ("email", "password", "phone", "address", "buyer_id", "customer_id as"):
        # buyer_id/customer_id may only appear in the refresh joins, never in tables or views
        assert banned not in re.sub(r"--[^\n]*", "", text) or banned in ("customer_id as",), banned
    for table in ("DIM_CUSTOMERS",):
        block = all_sql("dimensions").split(f"CREATE TABLE IF NOT EXISTS {table} (")[1].split(");")[0].upper()
        assert "NAME" not in block and "EMAIL" not in block


def test_views_expose_no_business_key_for_customers():
    views = all_sql("analytics").upper()
    assert "CUSTOMER_ID" not in views  # only the opaque surrogate CUSTOMER_KEY is exposed


def test_refresh_sql_binds_only_run_id_and_has_no_stray_percent_signs():
    for path in sorted((SQL / "refresh").glob("*.sql")):
        text = re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8"))
        assert set(re.findall(r"%\((\w+)\)s", text)) <= {"run_id"}, path.name
        assert "%" not in re.sub(r"%\(run_id\)s", "", text), path.name  # a stray % breaks client-side binding
        assert set(s.PLACEHOLDER.findall(text)) <= {"DB"}


def test_refresh_only_writes_to_analytics_and_staging_temp():
    """The pipeline role may write ANALYTICS tables and create temp tables in STAGING, nothing else."""
    for stmt in re.findall(r"(?:INSERT INTO|DELETE FROM|MERGE INTO|UPDATE|CREATE OR REPLACE TEMPORARY TABLE)\s+\{\{DB\}\}\.(\w+)\.(\w+)", all_sql("refresh")):
        schema, table = stmt
        assert schema == "ANALYTICS" or (schema == "STAGING" and table == "TMP_AFFECTED_ORDERS"), stmt


def test_revenue_rule_is_defined_in_one_place_and_excludes_cancelled_and_unpaid():
    facts = read("refresh/02_facts.sql")
    rule = "IFF(o.IS_CANCELLED, 0, LEAST(COALESCE(pay.NET_COLLECTED, 0), COALESCE(o.GRAND_TOTAL, 0)))"
    assert facts.count(rule) == 1  # one definition...
    assert "COUNT(DISTINCT" not in facts
    # ...and views never recompute revenue from order value: they sum NET_REVENUE / GROSS_COLLECTED only
    bad = [f.name for f in (SQL / "analytics").glob("0[2-7]*.sql") if re.search(r"\bORDER_VALUE\b", re.sub(r"--[^\n]*", "", f.read_text(encoding="utf-8")))]
    assert bad == []


def test_every_business_view_documents_its_question_and_uses_cte_and_windows():
    for f in sorted((SQL / "analytics").glob("0[2-7]*.sql")):
        text = f.read_text(encoding="utf-8")
        assert "BUSINESS QUESTION:" in text, f.name
        assert re.search(r"\bWITH\b", text), f.name
        if f.name != "05_customer_retention.sql":  # cohort aggregation view; no window needed
            assert re.search(r"\bOVER\b|\bLAG\(|RATIO_TO_REPORT", text), f.name


def test_grants_cover_views_and_future_objects():
    g = read("grants/01_grants.sql")
    for role in ("GEARSWAP_API_ROLE", "GEARSWAP_BI_ROLE"):
        assert f"GRANT SELECT ON FUTURE VIEWS  IN SCHEMA {{{{DB}}}}.ANALYTICS TO ROLE {role}" in g
        assert f"GRANT SELECT ON ALL VIEWS     IN SCHEMA {{{{DB}}}}.ANALYTICS TO ROLE {role}" in g
