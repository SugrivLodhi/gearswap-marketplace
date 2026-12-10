# Dimensional model (Phase 4)

**Facts** are measurable events (an order, a payment, a stock level). **Dimensions** describe the who/what/when of those events. Separating them makes questions simple (`SUM` a fact, `GROUP BY` a dimension), keeps definitions in one place, and lets BI tools join without knowing the source system.

## Star schema

```
DIM_DATE ─┐                ┌─ DIM_CUSTOMERS
          ├─ FACT_ORDERS ──┤
DIM_SELLERS ┘  FACT_ORDER_ITEMS ─ DIM_PRODUCTS ─ DIM_PRODUCT_VARIANTS
               FACT_PAYMENTS
               FACT_INVENTORY_SNAPSHOT
```

| Table | Grain (one row per...) |
|---|---|
| FACT_ORDERS | order |
| FACT_ORDER_ITEMS | order line |
| FACT_PAYMENTS | payment |
| FACT_INVENTORY_SNAPSHOT | variant per day |
| DIM_DATE | calendar day, from 2020-01-01 (Indian fiscal year, April to March) |
| DIM_CUSTOMERS / SELLERS / PRODUCTS / PRODUCT_VARIANTS | entity |

## Decisions

- **Surrogate keys** (AUTOINCREMENT) decouple the model from Mongo ids; each dimension has a `-1` "unknown" member so late or missing references never drop fact rows.
- **SCD type 1**: dimensions hold current values and overwrite on change. History is not kept.
- **Facts are rebuilt per order**: each run deletes and re-inserts the facts of orders changed since the run started, in one transaction. This is idempotent.
- **Inventory history starts at the first run**; it cannot be reconstructed earlier.
- DIM_PRODUCT_VARIANTS and FACT_INVENTORY_SNAPSHOT are additions beyond the original brief.
- Money rules: see `docs/business-metrics.md`.

## Running

The pipeline runs the refresh (`snowflake/sql/refresh/`) after loading STAGING. After deploying Phase 4 run `python -m src.cli run --full` once to populate the facts.

## Verification status

Unit and static tests pass (pipeline 58, snowflake 21). The SQL has **not** been executed on a real Snowflake account or any SQL engine; only fake connectors and static checks were used.
