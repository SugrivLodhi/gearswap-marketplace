# GearSwap data pipeline (Phase 3)

Moves operational data from MongoDB into Snowflake: **extract -> transform -> CSV -> PUT/COPY into RAW -> MERGE into STAGING -> quality checks**.

> ## Verification status
> **Verified** (automated, 51 tests): extraction against a real MongoDB (keyset pagination, windows, PII
> projection), validation/normalization, CSV output, MERGE SQL shape and column parity with the Phase 2
> DDL, orchestration order, failure handling, watermark safety, run lock, delete reconciliation, retries.
> The pipeline also ran against the seeded local MongoDB (dry run, 1,056 users / 516 products /
> 10,000 orders / 10,702 payments, 0 rejects) and inside Docker, where the Snowflake connector loads.
>
> **NOT verified: anything executed by Snowflake itself.** There is no Snowflake account here, so PUT,
> COPY INTO, MERGE, the control tables and the data-quality SQL have only been tested against a fake
> connector. Expect to fix small SQL details on the first real run. Start with `--entities users`.
>
> On the development Windows machine the Snowflake connector's native library is blocked by Application
> Control, so run the pipeline in Docker (below) or on Linux/macOS.

## How a run works

1. **Lock + bookkeeping.** Refuses to start if another run is `RUNNING` (stale after 2h). Records the run in `CONTROL.PIPELINE_RUNS`.
2. **Extract** each entity (`users, products, orders, payments`, parents first) from MongoDB in batches of 5,000
   using keyset pagination on `(updatedAt, _id)`. Memory is bounded to one batch. Only an allow-list of fields
   is requested: **email, password and buyer names never leave MongoDB.** Platform admins are excluded.
3. **Transform.** Validate, standardize (trim/upper-case statuses, UTC timestamps, 2-decimal money, nulls),
   flatten (order lines, product variants) and de-duplicate by business key. A document that fails validation
   is **rejected whole** with a reason (never loaded half-broken) and written to `rejects.csv`.
4. **Load.** CSV batch -> `PUT` to the internal stage -> `COPY INTO RAW.<table>` (append-only, tagged with the run id).
5. **Merge.** `MERGE` this run's RAW rows into `STAGING.STG_*` inside one transaction per entity. Derived fields
   (`IS_CANCELLED`, `LINE_TOTAL`, `NET_COLLECTED_AMOUNT`) are computed here, in SQL (ELT: transform in the warehouse).
6. **Advance the watermark** for that entity, only after its merge committed, and never backwards.
7. **Quality checks**, stored in `CONTROL.DATA_QUALITY_RESULTS`. Any failed check marks the run `FAILED`.

### Why re-running is always safe
RAW is append-only. The MERGE keeps the newest version per key (`QUALIFY ROW_NUMBER()`) and only overwrites when
the incoming `UPDATED_AT` is >= the stored one. So reading a document twice, re-running a batch, or the 5-minute
**overlap window** (incremental runs re-read a little before the watermark to catch late-committed writes) change nothing.
A crash anywhere means the next run re-reads data; it can never skip data.

### Incremental vs full
* First run for an entity (no watermark) reads everything. `--full` ignores watermarks and reloads all.
* Incremental extracts `updatedAt > watermark - overlap`.
* **Anything that changes a document must bump `updatedAt`.** Mongoose does it automatically. The admin API's
  product soft-delete did not, so it was patched in this phase (`admin-backend/routers/products.py`).

### Deletes
* **Soft deletes** (`isDeleted`) are ordinary updates and flow through the watermark.
* **Hard deletes** can't be seen by `updatedAt` (the admin API really deletes users). `--reconcile-deletes`
  (automatic with `--full`) fetches every live id for users/products and marks missing ones `IS_DELETED = TRUE`.
  It refuses to proceed if that would flag more than 20% of a table (wrong database / empty collection guard).
  Orders and payments are never deleted by the app; if you delete them by hand, run `--full` and investigate.

## Run it

```bash
cp data-pipeline/.env.example data-pipeline/.env      # fill in; never commit it
mkdir data-pipeline/secrets                            # put pipeline_key.p8 here (gitignored)

# Safe anywhere: extract + transform to CSV, no Snowflake needed
python -m src.cli run --full --dry-run --out ./out     # from data-pipeline/

# Docker (recommended; Linux Python 3.12)
docker compose --profile analytics run --rm pipeline run --full
docker compose --profile analytics run --rm pipeline run
docker compose --profile analytics run --rm pipeline status
```
Exit codes: `0` success, `1` run failed (details on the run row), `2` configuration error.

### Scheduling
Each run is self-contained, so any scheduler works. Example (every 30 minutes):
```cron
*/30 * * * * cd /path/to/gearswap-marketplace && docker compose --profile analytics run --rm pipeline run --triggered-by schedule >> /var/log/gearswap-pipeline.log 2>&1
```
Windows Task Scheduler: same command via `docker compose`, or a Kubernetes/ECS scheduled task. Warehouse cost
note: each run wakes `GEARSWAP_PIPELINE_WH` (auto-suspends after 60s), so a 30-minute cadence costs far less than always-on.

## Tests
```bash
cd data-pipeline
python -m venv .venv && .venv/Scripts/pip install -r requirements-dev.txt   # Linux: .venv/bin/pip
python -m pytest                    # integration tests need a local MongoDB (TEST_MONGODB_URI, default mongodb://[::1]:27017)
```
Integration tests use a throwaway database that is dropped afterwards and are skipped if MongoDB is unreachable.

## Layout
```
src/config/       settings from env (no secrets in code)
src/extract/      keyset-paginated MongoDB extraction, source counts, id listing
src/transform/    normalizers + per-entity validation/flattening
src/load/         csv_writer, sql (MERGE generation), snowflake_warehouse (all Snowflake I/O)
src/validation/   data-quality checks
src/pipeline.py   orchestration     src/cli.py   command line
```
Decisions: standard-library `csv` rather than pandas (rows are streamed one batch at a time; pandas added nothing).
