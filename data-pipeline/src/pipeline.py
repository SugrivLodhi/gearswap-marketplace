"""Orchestrates one pipeline run: extract (MongoDB) -> transform -> CSV -> load (Snowflake) -> verify.

State that makes re-runs safe:
  * RAW is append-only and every row is tagged with the run id.
  * The MERGE into STAGING is idempotent, so reading the same document twice is harmless.
  * A watermark only advances AFTER that entity's MERGE committed, and never moves backwards.
    A crash anywhere therefore re-reads data on the next run; it never skips any.
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from .config import Settings
from .entities import ENTITIES, SPECS
from .extract import count_source, iter_batches, iter_ids
from .load import CsvBatchWriter, PipelineError
from .transform import TABLE_COLUMNS, Reject, dedupe, transform_doc
from .entities import TABLE_KEYS
from .transform.normalize import utc_timestamp
from .validation import CheckResult, run_quality_checks

log = logging.getLogger(__name__)


@dataclass
class EntityStats:
    extracted: int = 0
    rejected: int = 0
    rejected_children: int = 0
    written: Dict[str, int] = field(default_factory=dict)
    loaded: Dict[str, int] = field(default_factory=dict)
    merged: Dict[str, list] = field(default_factory=dict)
    marked_deleted: int = 0
    watermark: Optional[str] = None
    since: Optional[str] = None

    def as_dict(self) -> dict:
        return {
            "extracted": self.extracted, "rejected": self.rejected, "written": self.written,
            "loaded": self.loaded, "merged": self.merged, "marked_deleted": self.marked_deleted,
            "since": self.since, "watermark": self.watermark,
        }


@dataclass
class RunSummary:
    run_id: str
    mode: str
    dry_run: bool
    status: str = "RUNNING"
    error: Optional[str] = None
    entities: Dict[str, EntityStats] = field(default_factory=dict)
    quality: List[CheckResult] = field(default_factory=list)
    rejects_file: Optional[Path] = None
    output_dir: Optional[Path] = None
    orders_refreshed: Optional[int] = None  # orders whose facts were rebuilt in ANALYTICS

    @property
    def ok(self) -> bool:
        return self.status == "SUCCESS"


def new_run_id(now: datetime) -> str:
    return f"{now.strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:8]}"


def _since_for(entity: str, mode: str, watermarks: Dict[str, datetime], overlap_seconds: int) -> Optional[datetime]:
    """Where this entity's extraction window starts. FULL, or an entity never loaded, reads everything."""
    if mode == "FULL":
        return None
    wm = watermarks.get(entity)
    return None if wm is None else wm - timedelta(seconds=overlap_seconds)


def run_pipeline(
    settings: Settings,
    mongo_db: Any,
    *,
    mode: str = "INCREMENTAL",
    entities: Sequence[str] = ENTITIES,
    triggered_by: str = "cli",
    warehouse: Any = None,  # None => dry run (no Snowflake, no state changes)
    output_dir: Optional[Path] = None,
    reconcile_deletes: Optional[bool] = None,
    now: Optional[datetime] = None,
) -> RunSummary:
    if mode not in ("FULL", "INCREMENTAL"):
        raise ValueError("mode must be FULL or INCREMENTAL")
    unknown = [e for e in entities if e not in SPECS]
    if unknown:
        raise ValueError(f"unknown entities: {unknown}")
    entities = [e for e in ENTITIES if e in entities]  # always parents-first
    now = now or datetime.now(timezone.utc)
    dry = warehouse is None
    run_id = new_run_id(now)
    summary = RunSummary(run_id=run_id, mode=mode, dry_run=dry)
    work_dir = Path(output_dir) if output_dir else settings.work_dir
    writer = CsvBatchWriter(work_dir, run_id)
    summary.output_dir = writer.root
    if reconcile_deletes is None:
        reconcile_deletes = mode == "FULL"
    all_rejects: List[Reject] = []
    log.info("run starting", extra={"run_id": run_id, "mode": mode, "entities": list(entities), "dry_run": dry})

    registered = False
    try:
        watermarks: Dict[str, datetime] = {}
        if not dry:
            warehouse.ensure_objects()
            active = warehouse.find_active_run(settings.stale_run_minutes)
            if active:
                raise PipelineError(f"another run ({active}) is still RUNNING; refusing to start a second one")
            warehouse.start_run(run_id, mode, triggered_by)
            registered = True
            watermarks = warehouse.get_watermarks()

        for entity in entities:
            spec = SPECS[entity]
            stats = summary.entities[entity] = EntityStats()
            since = _since_for(entity, mode, watermarks, settings.overlap_seconds)
            stats.since = utc_timestamp(since)
            max_updated: Optional[str] = None
            pending: Dict[str, List[dict]] = {t: [] for t in spec.raw_tables}
            writer_start = dict(writer.row_counts)

            def flush() -> None:
                for table, rows in pending.items():
                    if rows:
                        writer.write(table, dedupe(rows, TABLE_KEYS[table]))
                        rows.clear()

            for batch in iter_batches(mongo_db, spec, since=since, until=now, batch_size=settings.batch_size):
                for doc in batch:
                    stats.extracted += 1
                    rows, reject = transform_doc(entity, doc, run_id)
                    if reject:
                        stats.rejected += 1
                        if spec.child_field:
                            stats.rejected_children += len(doc.get(spec.child_field) or [])
                        all_rejects.append(reject)
                        continue
                    for table, trs in rows.items():
                        pending[table].extend(trs)
                    ts = utc_timestamp(doc["updatedAt"])
                    if max_updated is None or ts > max_updated:
                        max_updated = ts
                flush()
                log.info("batch transformed", extra={"run_id": run_id, "entity": entity, "extracted": stats.extracted})
            stats.written = {t: writer.row_counts.get(t, 0) - writer_start.get(t, 0) for t in spec.raw_tables}
            stats.watermark = max_updated

            if dry:
                continue

            # ---- load: PUT + COPY into RAW, MERGE into STAGING, then (and only then) advance the watermark
            for table in spec.raw_tables:
                files = writer.files.get(table, [])
                if files and stats.written[table]:
                    stats.loaded[table] = warehouse.load_table(table, files, run_id)
                else:
                    stats.loaded[table] = 0
            if stats.extracted and any(stats.written.values()):
                stats.merged = {k: list(v) for k, v in warehouse.merge_entity(entity, run_id).items()}
            if max_updated is not None:
                warehouse.set_watermark(entity, max_updated, run_id)

            if reconcile_deletes and entity in ("users", "products"):
                id_files = _write_id_files(mongo_db, spec, writer, settings.batch_size)
                stats.marked_deleted = warehouse.reconcile_deletes(entity, id_files, run_id)
            log.info("entity loaded", extra={"run_id": run_id, "entity": entity, **{k: v for k, v in stats.as_dict().items() if k != "merged"}})

        summary.rejects_file = writer.write_rejects(all_rejects) if all_rejects else None

        if not dry:
            # Rebuild dimensions and the facts of every touched order. Needs all four entities'
            # STAGING tables to exist, but works with any subset of entities in this run.
            summary.orders_refreshed = warehouse.refresh_analytics(run_id)
            log.info("analytics refreshed", extra={"run_id": run_id, "orders": summary.orders_refreshed})
            sources = {e: count_source(mongo_db, SPECS[e]) for e in entities}
            summary.quality = run_quality_checks(warehouse, run_id, summary.entities, sources, mode, analytics=True)
            warehouse.record_quality(run_id, summary.quality)
            failed = [c for c in summary.quality if not c.passed]
            if failed:
                names = ", ".join(sorted({f"{c.name}({c.entity})" for c in failed}))
                raise PipelineError(f"data quality checks failed: {names}")

        summary.status = "SUCCESS"
    except Exception as exc:  # recorded on the run row, logged, and reported to the caller
        summary.status = "FAILED"
        summary.error = f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}"[:1000]
        log.error("run failed", extra={"run_id": run_id, "error": summary.error}, exc_info=not isinstance(exc, PipelineError))
    finally:
        if not dry and registered:
            try:
                rows = {e: s.as_dict() for e, s in summary.entities.items()}
                rows["_analytics"] = {"orders_refreshed": summary.orders_refreshed}
                warehouse.finish_run(run_id, summary.status, rows, summary.error)
            except Exception as exc:
                log.error("could not record run result", extra={"run_id": run_id, "error": str(exc)[:200]})
        if not dry:
            writer.cleanup()  # uploaded batches are no longer needed locally
    log.info("run finished", extra={"run_id": run_id, "status": summary.status})
    return summary


def _write_id_files(mongo_db: Any, spec, writer: CsvBatchWriter, batch_size: int) -> List[Path]:
    import csv

    paths: List[Path] = []
    folder = writer.root / f"_live_ids_{spec.name}"
    folder.mkdir(parents=True, exist_ok=True)
    for i, ids in enumerate(iter_ids(mongo_db, spec, batch_size), start=1):
        p = folder / f"ids_{i:05d}.csv"
        with p.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["ID"])
            w.writerows([[x] for x in ids])
        paths.append(p)
    return paths
