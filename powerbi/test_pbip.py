"""Consistency checks for the generated PBIP project (no Power BI Desktop needed).

Run: python -m pytest powerbi
Checks that the generator output is current, every JSON file parses, and every
table/column/measure a visual references exists in the semantic model.
"""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build_pbip as b  # noqa: E402

ROOT = HERE / "GearSwap"


def setup_module(_):
    subprocess.run([sys.executable, str(HERE / "build_pbip.py")], check=True, capture_output=True)


def _fields(node):
    if isinstance(node, dict):
        for k in ("Column", "Measure"):
            if k in node and "Expression" in node[k] and "Property" in node[k]:
                ent = node[k]["Expression"].get("SourceRef", {}).get("Entity")
                if ent:
                    yield k, ent, node[k]["Property"]
        for v in node.values():
            yield from _fields(v)
    elif isinstance(node, list):
        for v in node:
            yield from _fields(v)


def test_all_json_parses():
    files = [p for p in ROOT.rglob("*") if p.is_file() and p.suffix in (".json", ".pbir", ".pbism", ".pbip")]
    files.append(ROOT / "GearSwap.SemanticModel" / ".platform")
    assert len(files) > 20
    for f in files:
        json.loads(f.read_text(encoding="utf-8"))


def test_visual_fields_exist_in_model():
    known = {t: {c for c, _ in cols} for t, (_, _, cols) in b.TABLES.items()}
    measures = {t: {m[0] for m in ms} for t, ms in b.MEASURES.items()}
    n = 0
    for f in ROOT.rglob("visual.json"):
        for kind, ent, prop in _fields(json.loads(f.read_text(encoding="utf-8"))):
            assert ent in known, f"{f}: unknown table {ent}"
            ok = prop in known[ent] if kind == "Column" else prop in measures.get(ent, set())
            assert ok, f"{f}: {kind} {ent}[{prop}] not in model"
            n += 1
    assert n > 40


def test_relationships_and_measures_reference_real_columns():
    for ft, fc, dt, dc in b.RELATIONSHIPS:
        assert fc in {c for c, _ in b.TABLES[ft][2]}
        assert dc in {c for c, _ in b.TABLES[dt][2]}
    for t, ms in b.MEASURES.items():
        assert t in b.TABLES
        for name, dax, *_ in ms:
            assert name and dax


def test_no_credentials_in_project():
    text = "".join(p.read_text(encoding="utf-8", errors="ignore") for p in ROOT.rglob("*") if p.is_file())
    low = text.lower()
    assert "password" not in low and "private key" not in low and "-----begin" not in low


def test_revenue_measure_uses_collected_not_order_value():
    dax = {m[0]: m[1] for m in b.MEASURES["Orders"]}
    assert "NET_REVENUE" in dax["Net Revenue"] and "ORDER_VALUE" not in dax["Net Revenue"]
