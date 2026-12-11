# Learning guide: how the analytics platform works

- **OLTP vs OLAP:** MongoDB serves the live app (many small reads/writes). Snowflake serves analysis (few big scans). Keeping them apart means reports never slow checkout.
- **ETL vs ELT:** the pipeline extracts and lightly cleans in Python, loads raw data to Snowflake, and does the transformation in SQL there (ELT). The raw copy is kept so logic can be re-run.
- **Layers:** RAW (exact copy, append-only) → STAGING (latest version of each record) → ANALYTICS (business model). Each layer can be rebuilt from the one before it.
- **Incremental load and watermark:** each run asks Mongo only for records changed since the last successful run (with a 5-minute overlap). The watermark moves only after the data is safely merged.
- **Idempotence:** running a load twice gives the same result, thanks to MERGE on business keys. That is why retries are safe.
- **Star schema:** facts (orders, payments) hold numbers; dimensions (date, customer, product, seller) describe them. See dimensional-model.md.
- **Surrogate keys and SCD1:** dimensions get their own integer keys; changes overwrite old values.
- **Window functions:** `RANK`, `LAG`, `RATIO_TO_REPORT` and moving averages in the `V_*` views compute rankings, growth and shares without self-joins.
- **Revenue discipline:** define money once (business-metrics.md). Order value, cancelled and refunded orders are not revenue.
- **Cost control:** warehouses bill only while running; see cost-guide.md.
- **Data quality:** every run checks counts, duplicates, nulls and revenue consistency, and records the results.
