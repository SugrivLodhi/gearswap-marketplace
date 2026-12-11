"""Write transformed rows to CSV batch files (one file per batch per table) for PUT + COPY INTO."""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Dict, Iterable, List

from ..transform import TABLE_COLUMNS


def _cell(value) -> str:
    if value is None:
        return ""  # the Snowflake file format maps empty fields to NULL
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


class CsvBatchWriter:
    """Files land in <work_dir>/<run_id>/<TABLE>/<TABLE>_<n>.csv, each with a header row."""

    def __init__(self, work_dir: Path, run_id: str) -> None:
        self.root = Path(work_dir) / run_id
        self._seq: Dict[str, int] = {}
        self.files: Dict[str, List[Path]] = {}
        self.row_counts: Dict[str, int] = {}

    def write(self, table: str, rows: Iterable[dict]) -> int:
        rows = list(rows)
        if not rows:
            return 0
        columns = TABLE_COLUMNS[table]
        seq = self._seq[table] = self._seq.get(table, 0) + 1
        path = self.root / table / f"{table}_{seq:05d}.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh, quoting=csv.QUOTE_MINIMAL)
            writer.writerow(columns)
            for row in rows:
                writer.writerow([_cell(row[c]) for c in columns])
        self.files.setdefault(table, []).append(path)
        self.row_counts[table] = self.row_counts.get(table, 0) + len(rows)
        return len(rows)

    def write_rejects(self, rejects) -> Path:
        path = self.root / "rejects.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["entity", "source_id", "reason"])
            for r in rejects:
                writer.writerow([r.entity, r.source_id, r.reason])
        return path

    def cleanup(self) -> None:
        for paths in self.files.values():
            for p in paths:
                p.unlink(missing_ok=True)
