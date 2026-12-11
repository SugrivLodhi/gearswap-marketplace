"""Generate the GearSwap Power BI project (PBIP: TMDL semantic model + PBIR report).

Run:  python powerbi/build_pbip.py
Output: powerbi/GearSwap/ (open GearSwap.pbip in Power BI Desktop, Dec-2025+ build).

Everything is generated from the table specs below, which mirror the Snowflake
ANALYTICS views in snowflake/sql/analytics/. No credentials are stored: the
server, warehouse, role and database are model parameters you edit in Desktop.
"""
import json
import shutil
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "GearSwap"
NAME = "GearSwap"

S, I, D, DT, B = "string", "int64", "double", "dateTime", "boolean"
M_TYPE = {S: "type text", I: "Int64.Type", D: "type number", DT: "type date", B: "type logical"}


def u(seed: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"gearswap/{seed}"))


# ---------------------------------------------------------------- tables
# name -> (snowflake object, kind, [(column, type, hidden)])
def cols(spec):
    out = []
    for item in spec.split():
        c, t = item.split(":")
        out.append((c, {"s": S, "i": I, "d": D, "t": DT, "b": B}[t]))
    return out


TABLES = {
    "DimDate": ("DIM_DATE", "Table", cols(
        "DATE_KEY:i FULL_DATE:t YEAR:i QUARTER:i MONTH:i MONTH_NAME:s YEAR_MONTH:s MONTH_START_DATE:t "
        "WEEK_START_DATE:t DAY_OF_MONTH:i DAY_OF_WEEK:i DAY_NAME:s IS_WEEKEND:b FISCAL_YEAR:i FISCAL_QUARTER:i")),
    "Orders": ("V_ORDERS", "View", cols(
        "ORDER_ID:s ORDER_DATE:t YEAR_MONTH:s MONTH_START_DATE:t YEAR:i QUARTER:i MONTH:i FISCAL_YEAR:i "
        "CUSTOMER_KEY:i CUSTOMER_CITY:s CUSTOMER_STATE:s STATUS:s IS_CANCELLED:b IS_REVENUE_ORDER:b "
        "DISCOUNT_CODE:s ITEM_COUNT:i UNITS:i ORDER_VALUE:d DISCOUNT:d TOTAL_GST:d GROSS_COLLECTED:d "
        "NET_REVENUE:d REFUNDED_AMOUNT:d")),
    "SalesItems": ("V_SALES_ITEMS", "View", cols(
        "ORDER_ID:s LINE_NUMBER:i ORDER_DATE:t YEAR_MONTH:s MONTH_START_DATE:t YEAR:i QUARTER:i MONTH:i "
        "FISCAL_YEAR:i CUSTOMER_KEY:i CUSTOMER_CITY:s CUSTOMER_STATE:s PRODUCT_KEY:i PRODUCT_NAME:s CATEGORY:s "
        "VARIANT_KEY:i SKU:s SELLER_KEY:i SELLER_NAME:s SELLER_CITY:s SELLER_STATE:s QUANTITY:i TAXABLE_AMOUNT:d "
        "GST_AMOUNT:d LINE_TOTAL:d ALLOCATED_DISCOUNT:d GROSS_COLLECTED:d NET_REVENUE:d IS_CANCELLED:b "
        "IS_REVENUE_ORDER:b")),
    "RevenueDaily": ("V_REVENUE_DAILY", "View", cols(
        "ORDER_DATE:t ORDERS_PLACED:i CANCELLED_ORDERS:i REVENUE_ORDERS:i UNITS_SOLD:i NET_REVENUE:d "
        "GROSS_COLLECTED:d REFUNDED_AMOUNT:d AVG_ORDER_VALUE_NET:d NET_REVENUE_7D_AVG:d NET_REVENUE_MTD:d")),
    "MonthlyTrend": ("V_MONTHLY_SALES_TREND", "View", cols(
        "MONTH_START_DATE:t YEAR_MONTH:s ORDERS_PLACED:i REVENUE_ORDERS:i CANCELLED_ORDERS:i NET_REVENUE:d "
        "GROSS_COLLECTED:d AVG_ORDER_VALUE_NET:d NET_REVENUE_MOM_GROWTH:d NET_REVENUE_YOY_GROWTH:d "
        "NET_REVENUE_3M_AVG:d IS_PARTIAL_MONTH:b")),
    "TopProducts": ("V_TOP_PRODUCTS", "View", cols(
        "PRODUCT_KEY:i PRODUCT_NAME:s CATEGORY:s SELLER_NAME:s NET_REVENUE:d UNITS_SOLD:i REVENUE_ORDERS:i "
        "REVENUE_RANK:i CATEGORY_RANK:i CATEGORY_REVENUE_SHARE:d OVERALL_REVENUE_SHARE:d "
        "CUMULATIVE_REVENUE_SHARE:d")),
    "SellerPerformance": ("V_SELLER_PERFORMANCE", "View", cols(
        "SELLER_KEY:i SELLER_NAME:s SELLER_STATE:s NET_REVENUE:d UNITS_SOLD:i ORDERS_RECEIVED:i REVENUE_ORDERS:i "
        "CANCELLED_ORDERS:i AVG_ORDER_VALUE_NET:d CANCELLATION_RATE:d ACTIVE_PRODUCTS:i REVENUE_RANK:i "
        "REVENUE_SHARE:d REVENUE_LAST_30D:d REVENUE_PRIOR_30D:d REVENUE_GROWTH_30D:d")),
    "CustomerRetention": ("V_CUSTOMER_RETENTION", "View", cols(
        "COHORT_MONTH:t MONTHS_SINCE_FIRST:i COHORT_SIZE:i ACTIVE_CUSTOMERS:i RETENTION_RATE:d")),
    "RepeatPurchase": ("V_REPEAT_PURCHASE", "View", cols(
        "PAYING_CUSTOMERS:i REPEAT_CUSTOMERS:i REPEAT_PURCHASE_RATE:d AVG_ORDERS_PER_CUSTOMER:d "
        "AVG_NET_REVENUE_PER_CUSTOMER:d")),
    "InventoryDemand": ("V_INVENTORY_DEMAND", "View", cols(
        "VARIANT_KEY:i SKU:s PRODUCT_KEY:i PRODUCT_NAME:s CATEGORY:s SELLER_KEY:i SELLER_NAME:s CURRENT_STOCK:i "
        "UNITS_LAST_30D:i UNITS_LAST_90D:i DAILY_DEMAND:d DAYS_OF_COVER:d STOCKOUT_RISK:s "
        "SUGGESTED_REORDER_UNITS:d COVER_RANK_IN_CATEGORY:i")),
}

INR = '"₹"#,0.00'   # rupee
MEASURES = {
    "Orders": [
        ("Net Revenue", "SUM ( Orders[NET_REVENUE] )", INR, "Collected money excluding GST. Cancelled/failed/refunded excluded."),
        ("Gross Collected", "SUM ( Orders[GROSS_COLLECTED] )", INR, "Collected money including GST."),
        ("Refunded", "SUM ( Orders[REFUNDED_AMOUNT] )", INR, None),
        ("Paid Orders", "CALCULATE ( COUNTROWS ( Orders ), Orders[IS_REVENUE_ORDER] = TRUE () )", "#,0", None),
        ("Cancelled Orders", "CALCULATE ( COUNTROWS ( Orders ), Orders[IS_CANCELLED] = TRUE () )", "#,0", None),
        ("Avg Order Value", "DIVIDE ( [Net Revenue], [Paid Orders] )", INR, None),
        ("Net Revenue LM", "CALCULATE ( [Net Revenue], DATEADD ( DimDate[FULL_DATE], -1, MONTH ) )", INR, None),
        ("Net Revenue MoM", "DIVIDE ( [Net Revenue] - [Net Revenue LM], [Net Revenue LM] )", "0.0%", None),
    ],
    "RepeatPurchase": [
        ("Paying Customers", "SUM ( RepeatPurchase[PAYING_CUSTOMERS] )", "#,0", None),
        ("Repeat Customers", "SUM ( RepeatPurchase[REPEAT_CUSTOMERS] )", "#,0", None),
        ("Repeat Purchase Rate", "DIVIDE ( [Repeat Customers], [Paying Customers] )", "0.0%", None),
        ("Avg Orders per Customer", "AVERAGE ( RepeatPurchase[AVG_ORDERS_PER_CUSTOMER] )", "0.00", None),
    ],
    "InventoryDemand": [
        ("SKUs", "COUNTROWS ( InventoryDemand )", "#,0", None),
        ("At-risk SKUs", 'CALCULATE ( COUNTROWS ( InventoryDemand ), InventoryDemand[STOCKOUT_RISK] IN { "STOCKED_OUT", "CRITICAL", "HIGH" } )', "#,0", None),
        ("Suggested Reorder Units", "SUM ( InventoryDemand[SUGGESTED_REORDER_UNITS] )", "#,0", None),
    ],
}

# many-to-one, single direction, fact/view -> dimension
RELATIONSHIPS = [
    ("Orders", "ORDER_DATE", "DimDate", "FULL_DATE"),
    ("SalesItems", "ORDER_DATE", "DimDate", "FULL_DATE"),
]
HIDE = {"DATE_KEY", "CUSTOMER_KEY", "PRODUCT_KEY", "VARIANT_KEY", "SELLER_KEY", "LINE_NUMBER"}
MONEY_COLS = {"NET_REVENUE", "GROSS_COLLECTED", "REFUNDED_AMOUNT", "ORDER_VALUE", "DISCOUNT", "TOTAL_GST",
              "TAXABLE_AMOUNT", "GST_AMOUNT", "LINE_TOTAL", "ALLOCATED_DISCOUNT", "AVG_ORDER_VALUE_NET",
              "NET_REVENUE_7D_AVG", "NET_REVENUE_MTD", "NET_REVENUE_3M_AVG", "REVENUE_LAST_30D", "REVENUE_PRIOR_30D",
              "AVG_NET_REVENUE_PER_CUSTOMER"}
PCT_COLS = {"CATEGORY_REVENUE_SHARE", "OVERALL_REVENUE_SHARE", "CUMULATIVE_REVENUE_SHARE", "CANCELLATION_RATE",
            "REVENUE_SHARE", "REVENUE_GROWTH_30D", "RETENTION_RATE", "REPEAT_PURCHASE_RATE",
            "NET_REVENUE_MOM_GROWTH", "NET_REVENUE_YOY_GROWTH"}


def write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def wjson(path: Path, obj):
    write(path, json.dumps(obj, indent=2) + "\n")


def q(name: str) -> str:
    return f"'{name}'" if " " in name or "-" in name else name


# ---------------------------------------------------------------- semantic model
def build_model(sm: Path):
    wjson(sm / "definition.pbism", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/semanticModel/definitionProperties/1.0.0/schema.json",
        "version": "4.2", "settings": {}})
    wjson(sm / ".platform", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "SemanticModel", "displayName": NAME},
        "config": {"version": "2.0", "logicalId": u("semanticmodel")}})
    d = sm / "definition"
    write(d / "database.tmdl", "database\n\tcompatibilityLevel: 1567\n")
    names = list(TABLES)
    write(d / "model.tmdl",
          "model Model\n\tculture: en-US\n\tdefaultPowerBIDataSourceVersion: powerBI_V3\n"
          "\tsourceQueryCulture: en-US\n\tdiscourageImplicitMeasures\n\n"
          + "".join(f"ref table {n}\n" for n in names)
          + "\nref expression SnowflakeServer\nref expression SnowflakeWarehouse\n"
            "ref expression SnowflakeRole\nref expression SnowflakeDatabase\nref expression SnowflakeSchema\n")
    exprs = [
        ("SnowflakeServer", "YOUR-ACCOUNT.snowflakecomputing.com", "e.g. GLDEZDJ-YP26246.snowflakecomputing.com"),
        ("SnowflakeWarehouse", "GEARSWAP_BI_WH", None),
        ("SnowflakeRole", "GEARSWAP_BI_ROLE", None),
        ("SnowflakeDatabase", "GEARSWAP_DEV", None),
        ("SnowflakeSchema", "ANALYTICS", None),
    ]
    write(d / "expressions.tmdl", "\n".join(
        f'expression {n} = "{v}" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]\n'
        f"\tlineageTag: {u('expr' + n)}\n" for n, v, _ in exprs))
    rel = []
    for ft, fc, dt, dc in RELATIONSHIPS:
        rel.append(f"relationship {u(f'{ft}.{fc}->{dt}.{dc}')}\n\tfromColumn: {ft}.{fc}\n\ttoColumn: {dt}.{dc}\n")
    write(d / "relationships.tmdl", "\n".join(rel))
    for t, (obj, kind, columns) in TABLES.items():
        L = [f"table {t}", f"\tlineageTag: {u('t' + t)}", ""]
        for n, desc, fmt, note in [(m[0], m[1], m[2], m[3]) for m in MEASURES.get(t, [])]:
            L.append(f"\tmeasure {q(n)} = {desc}")
            L.append(f"\t\tformatString: {fmt}")
            if note:
                L.append(f"\t\tdescription: {note}")
            L.append(f"\t\tlineageTag: {u('m' + t + n)}")
            L.append("")
        for c, dtp in columns:
            L.append(f"\tcolumn {c}")
            L.append(f"\t\tdataType: {dtp}")
            if c in HIDE:
                L.append("\t\tisHidden")
            if dtp == DT:
                L.append("\t\tformatString: Long Date" if c == "FULL_DATE" else "\t\tformatString: dd-MMM-yyyy")
            elif c in MONEY_COLS:
                L.append(f"\t\tformatString: {INR}")
            elif c in PCT_COLS:
                L.append("\t\tformatString: 0.0%")
            elif dtp == I:
                L.append("\t\tformatString: 0")
            L.append(f"\t\tlineageTag: {u('c' + t + c)}")
            L.append(f"\t\tsummarizeBy: {'sum' if dtp in (I, D) and c not in HIDE else 'none'}")
            L.append(f"\t\tsourceColumn: {c}")
            L.append("")
        types = ", ".join(f'{{"{c}", {M_TYPE[dtp]}}}' for c, dtp in columns)
        L += [f"\tpartition {t} = m", "\t\tmode: import", "\t\tsource =",
              "\t\t\tlet",
              "\t\t\t\tSource = Snowflake.Databases(SnowflakeServer, SnowflakeWarehouse, [Role = SnowflakeRole]),",
              "\t\t\t\tDb = Source{[Name = SnowflakeDatabase, Kind = \"Database\"]}[Data],",
              "\t\t\t\tSch = Db{[Name = SnowflakeSchema, Kind = \"Schema\"]}[Data],",
              f"\t\t\t\tObj = Sch{{[Name = \"{obj}\", Kind = \"{kind}\"]}}[Data],",
              f"\t\t\t\tTyped = Table.TransformColumnTypes(Obj, {{{types}}})",
              "\t\t\tin", "\t\t\t\tTyped", "",
              "\tannotation PBI_ResultType = Table", ""]
        write(d / "tables" / f"{t}.tmdl", "\n".join(L))


# ---------------------------------------------------------------- report
SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition"
PAGE_W, PAGE_H = 1280, 720
PALETTE = "#2563EB"


def col(t, c):
    return {"Column": {"Expression": {"SourceRef": {"Entity": t}}, "Property": c}}


def meas(t, m):
    return {"Measure": {"Expression": {"SourceRef": {"Entity": t}}, "Property": m}}


def agg(t, c, fn=0):  # 0 = Sum, 1=Avg
    return {"Aggregation": {"Expression": col(t, c), "Function": fn}}


def proj(field, t, name, active=None):
    p = {"field": field, "queryRef": f"{t}.{name}", "nativeQueryRef": name}
    if active:
        p["active"] = True
    return p


def title_obj(text):
    return {"title": [{"properties": {"show": {"expr": {"Literal": {"Value": "true"}}},
                                      "text": {"expr": {"Literal": {"Value": f"'{text}'"}}}}}]}


def visual(page, key, vtype, x, y, w, h, state, title=None, sort=None, topn=None):
    v = {"visualType": vtype, "query": {"queryState": state}, "drillFilterOtherVisuals": True}
    if sort:
        v["query"]["sortDefinition"] = {"sort": [{"field": sort[0], "direction": sort[1]}], "isDefaultSort": True}
    if title:
        v["visualContainerObjects"] = title_obj(title)
    c = {"$schema": f"{SCHEMA}/visualContainer/2.0.0/schema.json", "name": u(f"{page}.{key}")[:20],
         "position": {"x": x, "y": y, "z": 0, "height": h, "width": w, "tabOrder": 0},
         "visual": v}
    if topn:
        t, rank_col, n = topn
        c["filterConfig"] = {"filters": [{
            "name": u(f"{page}.{key}.rank")[:20], "type": "Advanced", "field": col(t, rank_col),
            "filter": {"Version": 2, "From": [{"Name": "s", "Entity": t, "Type": 0}],
                       "Where": [{"Condition": {"Comparison": {
                           "ComparisonKind": 3,
                           "Left": {"Column": {"Expression": {"SourceRef": {"Source": "s"}}, "Property": rank_col}},
                           "Right": {"Literal": {"Value": f"{n}L"}}}}}]},
            "howCreated": "User"}]}
    return c


def card(page, key, x, w, t, m, label):
    return visual(page, key, "card", x, 80, w, 100,
                  {"Values": {"projections": [proj(meas(t, m), t, m)]}}, title=label)


PAGES = []


def page(key, title, visuals):
    PAGES.append((key, title, visuals))


def build_pages():
    P = "overview"
    page(P, "Revenue Overview", [
        card(P, "k1", 20, 240, "Orders", "Net Revenue", "Net revenue (collected, ex-GST)"),
        card(P, "k2", 270, 240, "Orders", "Gross Collected", "Gross collected (incl. GST)"),
        card(P, "k3", 520, 240, "Orders", "Refunded", "Refunded"),
        card(P, "k4", 770, 240, "Orders", "Paid Orders", "Paid orders"),
        card(P, "k5", 1020, 240, "Orders", "Avg Order Value", "Avg order value"),
        visual(P, "trend", "lineChart", 20, 200, 800, 490, {
            "Category": {"projections": [proj(col("MonthlyTrend", "MONTH_START_DATE"), "MonthlyTrend", "MONTH_START_DATE", True)]},
            "Y": {"projections": [proj(agg("MonthlyTrend", "NET_REVENUE"), "MonthlyTrend", "Sum(NET_REVENUE)"),
                                  proj(agg("MonthlyTrend", "NET_REVENUE_3M_AVG"), "MonthlyTrend", "Sum(NET_REVENUE_3M_AVG)")]}},
            title="Monthly net revenue and 3-month average"),
        visual(P, "cat", "donutChart", 840, 200, 420, 490, {
            "Category": {"projections": [proj(col("SalesItems", "CATEGORY"), "SalesItems", "CATEGORY", True)]},
            "Y": {"projections": [proj(agg("SalesItems", "NET_REVENUE"), "SalesItems", "Sum(NET_REVENUE)")]}},
            title="Net revenue by category"),
    ])
    P = "products"
    page(P, "Products", [
        visual(P, "top", "barChart", 20, 80, 700, 610, {
            "Category": {"projections": [proj(col("TopProducts", "PRODUCT_NAME"), "TopProducts", "PRODUCT_NAME", True)]},
            "Y": {"projections": [proj(agg("TopProducts", "NET_REVENUE"), "TopProducts", "Sum(NET_REVENUE)")]}},
            title="Top 10 products by net revenue",
            sort=(agg("TopProducts", "NET_REVENUE"), "Descending"),
            topn=("TopProducts", "REVENUE_RANK", 10)),
        visual(P, "tbl", "tableEx", 740, 80, 520, 610, {
            "Values": {"projections": [proj(col("TopProducts", c), "TopProducts", c) for c in
                                       ("REVENUE_RANK", "PRODUCT_NAME", "CATEGORY", "NET_REVENUE", "UNITS_SOLD",
                                        "OVERALL_REVENUE_SHARE")]}},
            title="Product ranking", sort=(col("TopProducts", "REVENUE_RANK"), "Ascending")),
    ])
    P = "sellers"
    page(P, "Sellers", [
        visual(P, "bar", "barChart", 20, 80, 560, 610, {
            "Category": {"projections": [proj(col("SellerPerformance", "SELLER_NAME"), "SellerPerformance", "SELLER_NAME", True)]},
            "Y": {"projections": [proj(agg("SellerPerformance", "NET_REVENUE"), "SellerPerformance", "Sum(NET_REVENUE)")]}},
            title="Top 10 sellers by net revenue",
            sort=(agg("SellerPerformance", "NET_REVENUE"), "Descending"),
            topn=("SellerPerformance", "REVENUE_RANK", 10)),
        visual(P, "tbl", "tableEx", 600, 80, 660, 610, {
            "Values": {"projections": [proj(col("SellerPerformance", c), "SellerPerformance", c) for c in
                                       ("REVENUE_RANK", "SELLER_NAME", "SELLER_STATE", "NET_REVENUE",
                                        "REVENUE_ORDERS", "CANCELLATION_RATE", "REVENUE_GROWTH_30D")]}},
            title="Seller scorecard", sort=(col("SellerPerformance", "REVENUE_RANK"), "Ascending")),
    ])
    P = "customers"
    page(P, "Customers", [
        card(P, "k1", 20, 300, "RepeatPurchase", "Paying Customers", "Paying customers"),
        card(P, "k2", 340, 300, "RepeatPurchase", "Repeat Customers", "Repeat customers"),
        card(P, "k3", 660, 300, "RepeatPurchase", "Repeat Purchase Rate", "Repeat purchase rate"),
        card(P, "k4", 980, 280, "RepeatPurchase", "Avg Orders per Customer", "Avg orders per customer"),
        visual(P, "ret", "lineChart", 20, 200, 1240, 490, {
            "Category": {"projections": [proj(col("CustomerRetention", "MONTHS_SINCE_FIRST"), "CustomerRetention", "MONTHS_SINCE_FIRST", True)]},
            "Y": {"projections": [proj(agg("CustomerRetention", "RETENTION_RATE", 1), "CustomerRetention", "Avg(RETENTION_RATE)")]}},
            title="Average cohort retention by months since first purchase"),
    ])
    P = "inventory"
    page(P, "Inventory", [
        card(P, "k1", 20, 300, "InventoryDemand", "SKUs", "SKUs tracked"),
        card(P, "k2", 340, 300, "InventoryDemand", "At-risk SKUs", "At-risk SKUs (stocked out / critical / high)"),
        card(P, "k3", 660, 300, "InventoryDemand", "Suggested Reorder Units", "Suggested reorder units"),
        visual(P, "risk", "barChart", 20, 200, 480, 490, {
            "Category": {"projections": [proj(col("InventoryDemand", "STOCKOUT_RISK"), "InventoryDemand", "STOCKOUT_RISK", True)]},
            "Y": {"projections": [proj(meas("InventoryDemand", "SKUs"), "InventoryDemand", "SKUs")]}},
            title="SKUs by stockout risk"),
        visual(P, "tbl", "tableEx", 520, 200, 740, 490, {
            "Values": {"projections": [proj(col("InventoryDemand", c), "InventoryDemand", c) for c in
                                       ("PRODUCT_NAME", "SKU", "SELLER_NAME", "CURRENT_STOCK", "DAYS_OF_COVER",
                                        "STOCKOUT_RISK", "SUGGESTED_REORDER_UNITS")]}},
            title="Lowest days of cover", sort=(col("InventoryDemand", "DAYS_OF_COVER"), "Ascending")),
    ])


def build_report(rp: Path):
    wjson(rp / "definition.pbir", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definitionProperties/2.0.0/schema.json",
        "version": "4.0", "datasetReference": {"byPath": {"path": f"../{NAME}.SemanticModel"}}})
    wjson(rp / ".platform", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "Report", "displayName": NAME},
        "config": {"version": "2.0", "logicalId": u("report")}})
    d = rp / "definition"
    wjson(d / "version.json", {"$schema": f"{SCHEMA}/versionMetadata/1.0.0/schema.json", "version": "2.0.0"})
    wjson(d / "report.json", {
        "$schema": f"{SCHEMA}/report/3.0.0/schema.json",
        "themeCollection": {"baseTheme": {"name": "CY24SU10",
                                          "reportVersionAtImport": {"visual": "1.8.50", "report": "2.0.50", "page": "1.3.50"},
                                          "type": "SharedResources"}},
        "settings": {"useStylableVisualContainerHeader": True}})
    order = []
    for key, title, visuals in PAGES:
        pid = u("page." + key)[:20]
        order.append(pid)
        wjson(d / "pages" / pid / "page.json", {
            "$schema": f"{SCHEMA}/page/2.0.0/schema.json", "name": pid, "displayName": title,
            "displayOption": "FitToPage", "height": PAGE_H, "width": PAGE_W})
        for vis in visuals:
            wjson(d / "pages" / pid / "visuals" / vis["name"] / "visual.json", vis)
    wjson(d / "pages" / "pages.json", {"$schema": f"{SCHEMA}/pagesMetadata/1.0.0/schema.json",
                                       "pageOrder": order, "activePageName": order[0]})


def main():
    if ROOT.exists():
        shutil.rmtree(ROOT)
    build_model(ROOT / f"{NAME}.SemanticModel")
    build_pages()
    build_report(ROOT / f"{NAME}.Report")
    wjson(ROOT / f"{NAME}.pbip", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/pbip/pbipProperties/1.0.0/schema.json",
        "version": "1.0", "artifacts": [{"report": {"path": f"{NAME}.Report"}}],
        "settings": {"enableAutoRecovery": True}})
    write(ROOT / ".gitignore", "**/.pbi/localSettings.json\n**/.pbi/cache.abf\n")
    print(f"generated {ROOT}")


if __name__ == "__main__":
    main()
