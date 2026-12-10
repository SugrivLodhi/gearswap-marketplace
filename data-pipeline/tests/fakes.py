"""A fake warehouse that behaves like the real one closely enough to test orchestration."""
import csv
from datetime import datetime, timezone

from src.entities import SPECS, TABLE_KEYS
from src.load import PipelineError


def _staging_key(table, row):
    return tuple(row[k] for k in TABLE_KEYS[table])


class FakeWarehouse:
    db = "TESTDB"

    def __init__(self, *, active_run=None, fail_merge=None, fail_load=None):
        self.calls = []
        self.watermarks = {}
        self.raw = {}  # (table, run_id) -> list of rows
        self.staging = {}  # table -> {key: row}
        self.active_run = active_run
        self.fail_merge = fail_merge
        self.fail_load = fail_load
        self.finished = None
        self.quality = None
        self.deleted_marked = {}
        self.extra_scalars = {}

    # ---- bookkeeping
    def ensure_objects(self): self.calls.append("ensure_objects")
    def find_active_run(self, stale): self.calls.append("find_active_run"); return self.active_run
    def start_run(self, run_id, mode, by): self.calls.append(f"start_run:{mode}:{by}")
    def get_watermarks(self): self.calls.append("get_watermarks"); return dict(self.watermarks)
    def finish_run(self, run_id, status, rows, error): self.calls.append("finish_run"); self.finished = (status, rows, error)
    def record_quality(self, run_id, results): self.calls.append("record_quality"); self.quality = list(results)

    def set_watermark(self, entity, ts, run_id):
        self.calls.append(f"set_watermark:{entity}")
        cur = self.watermarks.get(entity)
        new = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S.%f").replace(tzinfo=timezone.utc)
        if cur is None or new >= cur:
            self.watermarks[entity] = new

    # ---- loading
    def load_table(self, table, files, run_id):
        self.calls.append(f"load:{table}")
        if self.fail_load == table:
            raise PipelineError("simulated load failure")
        rows = []
        for f in files:
            with open(f, newline="", encoding="utf-8") as fh:
                rows.extend(csv.DictReader(fh))
        self.raw[(table, run_id)] = rows
        return len(rows)

    def merge_entity(self, entity, run_id):
        self.calls.append(f"merge:{entity}")
        if self.fail_merge == entity:
            raise PipelineError("simulated merge failure")
        out = {}
        for table in SPECS[entity].raw_tables:
            stg = self.staging.setdefault(table, {})
            latest = {}
            for r in self.raw.get((table, run_id), []):
                k = _staging_key(table, r)
                if k not in latest or r["UPDATED_AT"] >= latest[k]["UPDATED_AT"]:
                    latest[k] = r
            ins = upd = 0
            for k, r in latest.items():
                if k not in stg:
                    stg[k] = r; ins += 1
                elif r["UPDATED_AT"] >= stg[k]["UPDATED_AT"]:
                    stg[k] = r; upd += 1
            out[f"merge {table}"] = (ins, upd)
        return out

    def reconcile_deletes(self, entity, id_files, run_id):
        self.calls.append(f"reconcile:{entity}")
        live = set()
        for f in id_files:
            with open(f, newline="", encoding="utf-8") as fh:
                live.update(r["ID"] for r in csv.DictReader(fh))
        table = SPECS[entity].raw_tables[0]
        gone = [k for k in self.staging.get(table, {}) if k[0] not in live]
        self.deleted_marked[entity] = gone
        return len(gone)

    def refresh_analytics(self, run_id):
        self.calls.append("refresh_analytics")
        if getattr(self, "fail_refresh", False):
            raise PipelineError("simulated refresh failure")
        return len(self.staging.get("ORDERS", {}))

    # ---- queries used by the quality checks
    def staging_row_count(self, raw_table): return len(self.staging.get(raw_table, {}))

    def scalar(self, sql, params=None):
        for key, value in self.extra_scalars.items():
            if key in sql:
                return value
        plain_count = sql.startswith("SELECT COUNT(*) FROM TESTDB.") and " WHERE " not in sql and "JOIN" not in sql and "(" not in sql[28:]
        if plain_count and ".STAGING.STG_" in sql:  # staging table size
            return len(self.staging.get(sql.split(".STG_")[1].split()[0], {}))
        if plain_count and ".ANALYTICS.FACT_" in sql:  # a fact mirrors its staging table
            return len(self.staging.get(sql.split(".FACT_")[1].split()[0], {}))
        if "_BATCH_ID = %(r)s" in sql:
            table = sql.split(".RAW.")[1].split()[0]
            return len(self.raw.get((table, params["r"]), []))
        return 0
