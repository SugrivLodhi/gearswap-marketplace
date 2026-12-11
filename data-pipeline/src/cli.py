"""Command line entry point.

    python -m src.cli run                       incremental run (full on first use)
    python -m src.cli run --full                reload everything (safe: MERGE is idempotent)
    python -m src.cli run --entities orders,payments
    python -m src.cli run --dry-run --out ./out extract + transform + write CSVs only; no Snowflake
    python -m src.cli status                    recent runs from CONTROL.PIPELINE_RUNS

Exit codes: 0 success, 1 run failed, 2 configuration/usage error.
Schedule it with cron / Task Scheduler / a container scheduler: each run is self-contained.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from .config import ConfigError, load_settings
from .entities import ENTITIES
from .extract import connect_mongo
from .load import PipelineError, SnowflakeWarehouse
from .logging_setup import configure_logging
from .pipeline import run_pipeline


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="gearswap-pipeline", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run the pipeline once")
    run.add_argument("--full", action="store_true", help="ignore watermarks and reload everything")
    run.add_argument("--entities", default=",".join(ENTITIES), help="comma-separated subset of: " + ", ".join(ENTITIES))
    run.add_argument("--dry-run", action="store_true", help="extract and transform to CSV only; do not touch Snowflake")
    run.add_argument("--out", type=Path, help="directory for CSV output (default: PIPELINE_WORK_DIR)")
    run.add_argument("--triggered-by", default="cli", help="label stored on the run row (e.g. schedule)")
    run.add_argument("--reconcile-deletes", action="store_true", help="also detect hard-deleted users/products (default on with --full)")
    st = sub.add_parser("status", help="show recent runs")
    st.add_argument("--limit", type=int, default=10)
    p.add_argument("--log-level", default="INFO")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    configure_logging(args.log_level)
    try:
        settings = load_settings()
        if args.command == "status":
            wh = SnowflakeWarehouse(settings.require_snowflake())
            wh.connect()
            try:
                for row in wh.recent_runs(args.limit):
                    print(" | ".join(str(c) for c in row))
            finally:
                wh.close()
            return 0

        entities = [e.strip() for e in args.entities.split(",") if e.strip()]
        bad = [e for e in entities if e not in ENTITIES]
        if bad:
            raise ConfigError(f"unknown entities: {bad}")
        mongo_db = connect_mongo(settings.mongodb_uri, settings.mongodb_database)
        wh = None
        if not args.dry_run:
            wh = SnowflakeWarehouse(settings.require_snowflake())
            wh.connect()
        try:
            summary = run_pipeline(
                settings, mongo_db, mode="FULL" if args.full else "INCREMENTAL", entities=entities,
                triggered_by=args.triggered_by, warehouse=wh, output_dir=args.out,
                reconcile_deletes=True if args.reconcile_deletes else None,
            )
        finally:
            if wh is not None:
                wh.close()
        print(json.dumps(
            {
                "run_id": summary.run_id, "mode": summary.mode, "dry_run": summary.dry_run, "status": summary.status,
                "error": summary.error, "output_dir": str(summary.output_dir) if summary.dry_run else None,
                "rejects_file": str(summary.rejects_file) if summary.rejects_file else None,
                "entities": {e: s.as_dict() for e, s in summary.entities.items()},
                "quality": [{"check": c.name, "entity": c.entity, "passed": c.passed, "source": c.source_count, "target": c.target_count} for c in summary.quality],
            },
            indent=2,
        ))
        return 0 if summary.ok else 1
    except (ConfigError, PipelineError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
