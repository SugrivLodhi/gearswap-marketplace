# GearSwap Power BI project

A Power BI Project (PBIP) that mirrors the Next.js `/admin/analytics` page. It reads the Snowflake `ANALYTICS` views directly with the read-only BI user. It never goes through Node or FastAPI.

## Open it
1. Install **Power BI Desktop** (current version). Enable *Options → Preview features → Power BI Project (.pbip) save option* and *Store reports using enhanced metadata format (PBIR)* if your build asks.
2. Open `powerbi/GearSwap/GearSwap.pbip`.
3. *Home → Transform data → Edit parameters*, then set:

   | Parameter | Value |
   |---|---|
   | SnowflakeServer | `<account>.snowflakecomputing.com` |
   | SnowflakeWarehouse | `GEARSWAP_BI_WH` |
   | SnowflakeRole | `GEARSWAP_BI_ROLE` |
   | SnowflakeDatabase | `GEARSWAP_DEV` |
   | SnowflakeSchema | `ANALYTICS` |
4. *Refresh*. When prompted, choose **Database** credentials: user `GEARSWAP_BI_USER` and its password (the one in your own `snowflake/manual/02-roles-users.sql` or secret store). The password is never saved in the project.

## Pages
Revenue Overview · Products · Sellers · Customers · Inventory (21 visuals, same metrics as the web dashboard).

## Model
Import mode. Ten tables (`DimDate`, `Orders`, `SalesItems` plus the pre-aggregated `V_*` views). `Orders` and `SalesItems` relate many-to-one to `DimDate[FULL_DATE]`. Measures (`Net Revenue`, `Gross Collected`, `Refunded`, `Paid Orders`, `Avg Order Value`, `Net Revenue MoM`, ...) sit on `Orders`, `RepeatPurchase`, `InventoryDemand`.

**Net Revenue is collected money excluding GST** (cancelled orders, failed payments and refunds excluded). It is never order value. See `docs/business-metrics.md`.

## Regenerate / test
```
python powerbi/build_pbip.py      # rewrites powerbi/GearSwap/
python -m pytest powerbi          # JSON parses, every visual field exists in the model, no credentials
```
Edit table/visual definitions in `build_pbip.py`, not the generated files. If you tweak the report in Desktop and want to keep it, stop regenerating.

## Verification status
Validated: every JSON file against Microsoft's PBIR/PBIP schemas, visual field references against the model, the Snowflake view columns against the DDL. **Not verified:** opening in Power BI Desktop, TMDL parsing by Desktop, and the visuals' look. Report any load error and it will be fixed in the generator.
