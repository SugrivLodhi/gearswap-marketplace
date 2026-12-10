# Power BI setup

Power BI connects straight to Snowflake with the read-only BI user. It never goes through the Node or FastAPI services.

**Status:** these steps are written from Snowflake's and Power BI's documented behaviour. They have not been run: there is no Snowflake account or Power BI Desktop in the build environment, and no `.pbix` file is included.

## 1. Connect
1. Power BI Desktop → Get Data → **Snowflake**.
2. Server: `<account>.snowflakecomputing.com`. Warehouse: `GEARSWAP_BI_WH`.
3. Advanced options: Role `GEARSWAP_BI_ROLE`, and the SQL statement left empty.
4. Sign in with user `GEARSWAP_BI_USER` and the password you gave `snowflake/setup.py` (it is not stored in the repo).
5. Navigate to `GEARSWAP_ANALYTICS` → `ANALYTICS`.

The role has SELECT on everything in `ANALYTICS` (dimensions, facts, views) and nothing else. No table there holds email, password, phone or address.

## 2. Import or DirectQuery
- **Import (recommended):** scheduled refresh after the pipeline runs. Cheapest: the warehouse only wakes during refresh (auto-suspend 60 s).
- **DirectQuery:** live, but every visual interaction runs a query and costs credits. Use only for small views.

## 3. Model
Load the star schema and relate on surrogate keys (many-to-one, single direction, from fact to dimension):

| Fact column | Dimension |
|---|---|
| FACT_ORDERS.ORDER_DATE_KEY / FACT_ORDER_ITEMS.ORDER_DATE_KEY / FACT_INVENTORY_SNAPSHOT.SNAPSHOT_DATE_KEY | DIM_DATE |
| FACT_ORDERS.CUSTOMER_KEY / FACT_ORDER_ITEMS.CUSTOMER_KEY | DIM_CUSTOMERS |
| FACT_ORDER_ITEMS.SELLER_KEY / FACT_INVENTORY_SNAPSHOT.SELLER_KEY (orders have no single seller) | DIM_SELLERS |
| FACT_ORDER_ITEMS.PRODUCT_KEY / FACT_INVENTORY_SNAPSHOT.PRODUCT_KEY | DIM_PRODUCTS |
| FACT_ORDER_ITEMS.VARIANT_KEY / FACT_INVENTORY_SNAPSHOT.VARIANT_KEY | DIM_PRODUCT_VARIANTS |

Mark DIM_DATE as the date table. The `V_*` views are ready-made for common pages and can be used instead of modelling.

## 4. Measures (DAX)
Revenue rules are already applied in the data. Do not recompute them from order value.

```
Net Revenue      = SUM ( FACT_ORDERS[COLLECTED_EX_GST] )
Gross Collected  = SUM ( FACT_ORDERS[COLLECTED_AMOUNT] )
Refunded         = SUM ( FACT_ORDERS[REFUNDED_AMOUNT] )
Paid Orders      = CALCULATE ( COUNTROWS ( FACT_ORDERS ), FACT_ORDERS[IS_REVENUE_ORDER] = TRUE )
Avg Order Value  = DIVIDE ( [Net Revenue], [Paid Orders] )
Net Revenue MoM  = DIVIDE ( [Net Revenue] - CALCULATE ( [Net Revenue], DATEADD ( DIM_DATE[FULL_DATE], -1, MONTH ) ),
                            CALCULATE ( [Net Revenue], DATEADD ( DIM_DATE[FULL_DATE], -1, MONTH ) ) )
```

## 5. Suggested pages
Revenue (daily/monthly trend, KPIs) · Products (top products, category share) · Sellers · Customers (cohort retention, repeat rate) · Inventory (days of cover, stockout risk).

## 6. Security
- Keep the BI password in Power BI's credential store or a secret manager. Rotate it by re-running `snowflake/setup.py` with a new password.
- If your account uses network policies, restrict `GEARSWAP_BI_USER` to your Power BI gateway or office IPs.
- Publishing a report shares its data with viewers; apply workspace roles accordingly.
