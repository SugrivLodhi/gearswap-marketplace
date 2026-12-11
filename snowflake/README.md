# GearSwap Snowflake setup (Phase 2)

Provisions the `GEARSWAP_ANALYTICS` database, schemas, warehouses, roles, users and tables.

> **Verification status: NOT run against a real Snowflake account.** The SQL has been written
> and reviewed, and `setup.py` (rendering, validation, ordering, secret redaction, grant design)
> is covered by offline tests. Nothing here has been executed by Snowflake yet. Statements most
> worth watching on the first real run: the `SYSDATE()` column defaults, `CREATE RESOURCE MONITOR`
> triggers, and the `FUTURE` grants. Run `sql/verify/01_verify_access.sql` afterwards.

## What gets created

| Object | Purpose |
|---|---|
| Database `GEARSWAP_ANALYTICS` | Everything below lives here |
| Schema `RAW` | Append-only landing copy of extracted data (6 tables), CSV file format, internal stage |
| Schema `STAGING` | Latest cleaned record per business key (6 `STG_*` tables), kept current by MERGE |
| Schema `ANALYTICS` | Facts, dimensions and views (built in Phase 4). The only schema the API and Power BI can read |
| Schema `CONTROL` | `PIPELINE_WATERMARKS`, `PIPELINE_RUNS`, `DATA_QUALITY_RESULTS` |
| Warehouses `GEARSWAP_{PIPELINE,API,BI}_WH` | X-Small, auto-suspend 60s, auto-resume, start suspended, statement timeouts |
| Roles `GEARSWAP_{PIPELINE,API,BI}_ROLE` | Least privilege, see below |
| Users `GEARSWAP_{PIPELINE,API}_USER` | Key-pair auth, no password |
| User `GEARSWAP_BI_USER` | Password (Power BI's connector needs one) |
| Resource monitor `GEARSWAP_RM` (optional) | Notify at 80%, suspend at 100%, hard stop at 110% of your credit budget |

Design decisions worth knowing:

- **A fourth schema, `CONTROL`**, was added to your RAW/STAGING/ANALYTICS design. The API role must
  read pipeline run history (`GET /admin/pipeline/runs`) but must not see RAW or STAGING, so run
  history needs its own schema. The API role can read only `CONTROL.PIPELINE_RUNS`.
- **No personal data is loaded.** Email, password hashes and any buyer name are never extracted.
  Customers are an opaque `USER_ID` plus city/state/country. Only sellers carry a `DISPLAY_NAME`
  (a business name).
- **Dimensions and facts are not created yet.** Their design (grain, surrogate keys, `DIM_DATE`)
  belongs to Phase 4. `FUTURE` grants mean they get the right privileges automatically.
- **Who owns what:** `SYSADMIN` creates all tables. The pipeline role can `CREATE TABLE IF NOT EXISTS`
  in RAW/STAGING/CONTROL (so the pipeline can self-heal) but cannot change `ANALYTICS` structure.
  The API and BI roles cannot write anywhere.

## Run it

You need a Snowflake account (a trial works) and a user who can use `ACCOUNTADMIN`, `SYSADMIN` and
`SECURITYADMIN`. Use a throwaway database first: `GEARSWAP_DB=GEARSWAP_DEV`.

```bash
pip install -r snowflake/requirements.txt          # Python 3.11/3.12 recommended

# key pairs for the two service users (keep the .p8 private keys OUT of git)
openssl genrsa 2048 | openssl pkcs8 -topk8 -inform PEM -out pipeline_key.p8 -nocrypt
openssl rsa -in pipeline_key.p8 -pubout -out pipeline_key.pub
openssl genrsa 2048 | openssl pkcs8 -topk8 -inform PEM -out api_key.p8 -nocrypt
openssl rsa -in api_key.p8 -pubout -out api_key.pub

export SNOWFLAKE_ACCOUNT=<orgname-accountname>
export SNOWFLAKE_ADMIN_USER=<your admin user>
export SNOWFLAKE_ADMIN_PASSWORD=...                # or SNOWFLAKE_ADMIN_AUTHENTICATOR=externalbrowser
export RESOURCE_MONITOR_CREDITS=10                 # YOUR monthly budget; omit to skip the monitor
export PIPELINE_PUBLIC_KEY_FILE=pipeline_key.pub
export API_PUBLIC_KEY_FILE=api_key.pub
export BI_PASSWORD='<14+ chars>'

python snowflake/setup.py --dry-run                # review the SQL first (secrets are redacted)
python snowflake/setup.py                          # then run it
python snowflake/setup.py --only tables            # re-run just one area
```

Steps whose input is missing (a key file, the password, the credit budget) are skipped with a
message, so you can create users later. Re-running is safe: every statement is idempotent, and
re-running with a new key or password rotates it.

## Prove the permissions work

Run the statements in `sql/verify/01_verify_access.sql`. The comments say which must succeed and
which **must fail**. The "must fail" ones matter most: they show the API/BI roles really are read-only.

## Tests (offline, no Snowflake needed)

```bash
python -m pytest snowflake/tests
```
