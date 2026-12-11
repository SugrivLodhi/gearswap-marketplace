#!/usr/bin/env python3
"""
Provision the GearSwap Snowflake objects by running the SQL in snowflake/sql/.

    python snowflake/setup.py --dry-run          # print the SQL (secrets redacted); no connection
    python snowflake/setup.py                    # run it for real

Needs an admin user able to use ACCOUNTADMIN, SYSADMIN and SECURITYADMIN. Everything is
read from environment variables; nothing secret is accepted on the command line or logged.

  SNOWFLAKE_ACCOUNT              account identifier, e.g. xy12345.eu-west-1
  SNOWFLAKE_ADMIN_USER
  SNOWFLAKE_ADMIN_PASSWORD       or set SNOWFLAKE_ADMIN_AUTHENTICATOR=externalbrowser (SSO)

  GEARSWAP_DB                    database name            (default GEARSWAP_ANALYTICS)
  RESOURCE_MONITOR_CREDITS       monthly credit budget    (optional; skips the monitor if unset)
  PIPELINE_PUBLIC_KEY_FILE       PEM public key for GEARSWAP_PIPELINE_USER  (skips the user if unset)
  API_PUBLIC_KEY_FILE            PEM public key for GEARSWAP_API_USER       (skips the user if unset)
  BI_PASSWORD                    password for GEARSWAP_BI_USER, 14+ chars   (skips the user if unset)

Every SQL statement is idempotent (IF NOT EXISTS / GRANT), so re-running is safe.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

SQL_DIR = Path(__file__).resolve().parent / "sql"
PLACEHOLDER = re.compile(r"\{\{([A-Z_]+)\}\}")
SECRET_VARS = {"PIPELINE_PUBLIC_KEY", "API_PUBLIC_KEY", "BI_PASSWORD"}


@dataclass(frozen=True)
class Step:
    file: str
    needs: tuple[str, ...] = ()  # variables that must be set, otherwise the step is skipped
    optional: bool = False


# Order matters: grants need the tables, tables need the schemas, and so on.
PLAN: tuple[Step, ...] = (
    Step("database/01_database.sql", ("DB",)),
    Step("schemas/01_schemas.sql", ("DB",)),
    Step("warehouse/01_warehouses.sql"),
    Step("warehouse/02_resource_monitor.sql", ("RESOURCE_MONITOR_CREDITS",), optional=True),
    Step("roles/01_roles.sql"),
    Step("roles/02_user_pipeline.sql", ("PIPELINE_PUBLIC_KEY",), optional=True),
    Step("roles/03_user_api.sql", ("API_PUBLIC_KEY",), optional=True),
    Step("roles/04_user_bi.sql", ("BI_PASSWORD",), optional=True),
    Step("tables/01_raw.sql", ("DB",)),
    Step("tables/02_staging.sql", ("DB",)),
    Step("tables/03_control.sql", ("DB",)),
    Step("dimensions/01_dim_date.sql", ("DB",)),
    Step("dimensions/02_dim_customers.sql", ("DB",)),
    Step("dimensions/03_dim_sellers.sql", ("DB",)),
    Step("dimensions/04_dim_products.sql", ("DB",)),
    Step("dimensions/05_dim_product_variants.sql", ("DB",)),
    Step("facts/01_fact_orders.sql", ("DB",)),
    Step("facts/02_fact_order_items.sql", ("DB",)),
    Step("facts/03_fact_payments.sql", ("DB",)),
    Step("facts/04_fact_inventory_snapshot.sql", ("DB",)),
    Step("analytics/01_base_views.sql", ("DB",)),
    Step("analytics/02_revenue_dashboard.sql", ("DB",)),
    Step("analytics/03_top_products.sql", ("DB",)),
    Step("analytics/04_seller_performance.sql", ("DB",)),
    Step("analytics/05_customer_retention.sql", ("DB",)),
    Step("analytics/06_monthly_sales_trend.sql", ("DB",)),
    Step("analytics/07_inventory_demand.sql", ("DB",)),
    Step("grants/01_grants.sql", ("DB",)),
)

_B64 = re.compile(r"^[A-Za-z0-9+/=]+$")


class SetupError(Exception):
    pass


def clean_public_key(pem_or_b64: str) -> str:
    """Accept a PEM public key (or bare base64) and return the base64 body Snowflake wants."""
    body = "".join(
        line.strip()
        for line in pem_or_b64.strip().splitlines()
        if line.strip() and not line.startswith("-----")
    )
    if not body or not _B64.match(body):
        raise SetupError("public key is not valid PEM/base64")
    return body


def sql_escape(value: str) -> str:
    """Escape for use inside a single-quoted Snowflake string literal."""
    return value.replace("\\", "\\\\").replace("'", "''")


def build_variables(env: dict[str, str]) -> dict[str, str]:
    """Validate configuration from the environment and return the template variables."""
    out: dict[str, str] = {}

    db = env.get("GEARSWAP_DB", "GEARSWAP_ANALYTICS").strip().upper()
    if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,254}", db):
        raise SetupError("GEARSWAP_DB must be an unquoted Snowflake identifier (A-Z, 0-9, _)")
    out["DB"] = db

    credits = env.get("RESOURCE_MONITOR_CREDITS", "").strip()
    if credits:
        if not credits.isdigit() or not 1 <= int(credits) <= 100_000:
            raise SetupError("RESOURCE_MONITOR_CREDITS must be a whole number between 1 and 100000")
        out["RESOURCE_MONITOR_CREDITS"] = credits

    for var, file_var in (("PIPELINE_PUBLIC_KEY", "PIPELINE_PUBLIC_KEY_FILE"), ("API_PUBLIC_KEY", "API_PUBLIC_KEY_FILE")):
        path = env.get(file_var, "").strip()
        if path:
            try:
                out[var] = clean_public_key(Path(path).read_text(encoding="utf-8"))
            except OSError as exc:
                raise SetupError(f"cannot read {file_var}: {exc.strerror}") from None

    password = env.get("BI_PASSWORD", "")
    if password:
        if len(password) < 14:
            raise SetupError("BI_PASSWORD must be at least 14 characters")
        out["BI_PASSWORD"] = sql_escape(password)
    return out


def render(template: str, variables: dict[str, str], *, redact: bool = False) -> str:
    """Substitute {{VAR}} placeholders. Raises if any placeholder has no value."""

    def sub(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in variables:
            raise SetupError(f"no value for placeholder {{{{{name}}}}}")
        return "<redacted>" if redact and name in SECRET_VARS else variables[name]

    return PLACEHOLDER.sub(sub, template)


def plan_steps(variables: dict[str, str], only: str | None = None) -> tuple[list[Step], list[Step]]:
    """Split PLAN into (steps to run, steps skipped because their inputs are missing)."""
    run: list[Step] = []
    skipped: list[Step] = []
    for step in PLAN:
        if only and only not in step.file:
            continue
        if all(n in variables for n in step.needs):
            run.append(step)
        elif step.optional:
            skipped.append(step)
        else:
            raise SetupError(f"{step.file} needs {', '.join(step.needs)}")
    return run, skipped


def connect(env: dict[str, str]):
    try:
        import snowflake.connector  # imported lazily: --dry-run and tests don't need it
    except ImportError:
        raise SetupError("snowflake-connector-python is not installed (pip install -r snowflake/requirements.txt)") from None

    missing = [k for k in ("SNOWFLAKE_ACCOUNT", "SNOWFLAKE_ADMIN_USER") if not env.get(k)]
    if missing:
        raise SetupError(f"missing environment variables: {', '.join(missing)}")
    kwargs = {"account": env["SNOWFLAKE_ACCOUNT"], "user": env["SNOWFLAKE_ADMIN_USER"]}
    if env.get("SNOWFLAKE_ADMIN_AUTHENTICATOR"):
        kwargs["authenticator"] = env["SNOWFLAKE_ADMIN_AUTHENTICATOR"]
    elif env.get("SNOWFLAKE_ADMIN_PASSWORD"):
        kwargs["password"] = env["SNOWFLAKE_ADMIN_PASSWORD"]
    else:
        raise SetupError("set SNOWFLAKE_ADMIN_PASSWORD or SNOWFLAKE_ADMIN_AUTHENTICATOR=externalbrowser")
    return snowflake.connector.connect(**kwargs)


def main(argv: list[str] | None = None, env: dict[str, str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="print the SQL with secrets redacted; do not connect")
    parser.add_argument("--only", help="run only steps whose file path contains this text (e.g. tables)")
    args = parser.parse_args(argv)
    env = dict(os.environ) if env is None else env

    try:
        variables = build_variables(env)
        steps, skipped = plan_steps(variables, args.only)
        for step in skipped:
            print(f"-- SKIP {step.file}: set {', '.join(step.needs)} to include it", file=sys.stderr)

        if args.dry_run:
            for step in steps:
                print(f"-- ===== {step.file} =====")
                print(render((SQL_DIR / step.file).read_text(encoding="utf-8"), variables, redact=True))
            return 0

        conn = connect(env)
        try:
            for step in steps:
                sql = render((SQL_DIR / step.file).read_text(encoding="utf-8"), variables)
                print(f"running {step.file} ...", flush=True)
                conn.execute_string(sql)  # splits and runs each statement in order
            print("setup complete")
        finally:
            conn.close()
        return 0
    except SetupError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # Snowflake errors: show the message, never the SQL (it may hold secrets)
        print(f"error: {type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
