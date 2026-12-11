# Snowflake cost guide

Figures are estimates for planning. Snowflake pricing depends on edition, region and contract: **check your own rate**. An X-Small warehouse uses about 1 credit per hour while running, billed per second after a 60-second minimum each time it resumes.

## What this design does to keep cost low
- Three X-Small warehouses, auto-suspend 60 s, auto-resume.
- Incremental loads only; the full reload is an explicit flag.
- ELT merges and the fact refresh touch only changed orders.
- The API caches 60 s and times queries out at 30 s. Power BI should use Import mode.
- A resource monitor notifies at 80%, suspends at 100% and suspends immediately at 110% of a monthly credit quota you choose.

## Rough monthly estimate (pipeline warehouse)
| Schedule | Billed time per run (est.) | ~Credits / month |
|---|---|---|
| Daily | ~3 min | ~1.5 |
| Hourly | ~3 min | ~35 |
| Every 5 min | ~2 min + 1 min idle each | far above, avoid |

Add small amounts for API and Power BI refresh. Storage for this data volume (about 10k orders) is a few MB: negligible. Measure real runs with `SNOWFLAKE.ACCOUNT_USAGE.WAREHOUSE_METERING_HISTORY` before setting the quota.

## Habits
Pick the least frequent schedule the business accepts; don't use DirectQuery for large visuals; leave the quota set; review credit use weekly for the first month.
