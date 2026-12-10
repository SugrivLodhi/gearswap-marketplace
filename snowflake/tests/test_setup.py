"""Offline tests for snowflake/setup.py. No Snowflake connection is made."""
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import setup as s  # noqa: E402

PEM = "-----BEGIN PUBLIC KEY-----\nMIIBIjANBgkq\nhkiG9w0BAQEF\n-----END PUBLIC KEY-----\n"


def env(**kw):
    return {k: v for k, v in kw.items()}


def test_default_db_and_validation():
    assert s.build_variables({})["DB"] == "GEARSWAP_ANALYTICS"
    assert s.build_variables({"GEARSWAP_DB": "gearswap_dev"})["DB"] == "GEARSWAP_DEV"
    for bad in ["x; DROP DATABASE y", "1abc", "a-b", 'a"b']:
        with pytest.raises(s.SetupError):
            s.build_variables({"GEARSWAP_DB": bad})


def test_credit_budget_validation():
    assert s.build_variables({"RESOURCE_MONITOR_CREDITS": "25"})["RESOURCE_MONITOR_CREDITS"] == "25"
    for bad in ["0", "-1", "abc", "1e3", "100001"]:
        with pytest.raises(s.SetupError):
            s.build_variables({"RESOURCE_MONITOR_CREDITS": bad})


def test_public_key_cleaning(tmp_path):
    assert s.clean_public_key(PEM) == "MIIBIjANBgkqhkiG9w0BAQEF"
    with pytest.raises(s.SetupError):
        s.clean_public_key("-----BEGIN PUBLIC KEY-----\nnot base64 !!\n-----END PUBLIC KEY-----")
    f = tmp_path / "k.pub"
    f.write_text(PEM)
    assert s.build_variables({"API_PUBLIC_KEY_FILE": str(f)})["API_PUBLIC_KEY"] == "MIIBIjANBgkqhkiG9w0BAQEF"
    with pytest.raises(s.SetupError):
        s.build_variables({"API_PUBLIC_KEY_FILE": str(tmp_path / "missing.pub")})


def test_password_is_checked_and_escaped():
    with pytest.raises(s.SetupError):
        s.build_variables({"BI_PASSWORD": "short"})
    pw = "abc'def\\ghij1234567"  # quote and backslash must not break out of the literal
    escaped = s.build_variables({"BI_PASSWORD": pw})["BI_PASSWORD"]
    assert escaped == "abc''def\\\\ghij1234567"
    sql = s.render("PASSWORD = '{{BI_PASSWORD}}'", {"BI_PASSWORD": escaped})
    assert sql == "PASSWORD = 'abc''def\\\\ghij1234567'"


def test_render_and_redaction():
    v = {"DB": "D", "BI_PASSWORD": "secret-value-xyz"}
    assert s.render("{{DB}} {{BI_PASSWORD}}", v) == "D secret-value-xyz"
    out = s.render("{{DB}} {{BI_PASSWORD}}", v, redact=True)
    assert "secret-value-xyz" not in out and out == "D <redacted>"
    with pytest.raises(s.SetupError):
        s.render("{{DB}} {{NOPE}}", {"DB": "D"})


def test_every_sql_placeholder_is_known_and_supplied_by_its_step():
    known = {"DB", "RESOURCE_MONITOR_CREDITS", "PIPELINE_PUBLIC_KEY", "API_PUBLIC_KEY", "BI_PASSWORD"}
    for step in s.PLAN:
        text = (s.SQL_DIR / step.file).read_text(encoding="utf-8")
        used = set(s.PLACEHOLDER.findall(text))
        assert used <= known, f"{step.file}: unknown placeholders {used - known}"
        assert used <= set(step.needs), f"{step.file}: uses {used - set(step.needs)} without declaring it in PLAN"


def test_every_sql_file_is_in_the_plan():
    planned = {step.file for step in s.PLAN}
    on_disk = {p.relative_to(s.SQL_DIR).as_posix() for p in s.SQL_DIR.rglob("*.sql") if p.parent.name not in ("verify", "refresh")}  # refresh/ is run by the pipeline, not setup.py
    assert planned == on_disk


def test_plan_skips_optional_steps_without_inputs():
    run, skipped = s.plan_steps({"DB": "D"})
    assert {x.file for x in skipped} == {
        "warehouse/02_resource_monitor.sql",
        "roles/02_user_pipeline.sql",
        "roles/03_user_api.sql",
        "roles/04_user_bi.sql",
    }
    assert [x.file for x in run][-1] == "grants/01_grants.sql"  # grants last: tables must exist first
    run_all, skipped_all = s.plan_steps(
        {"DB": "D", "RESOURCE_MONITOR_CREDITS": "5", "PIPELINE_PUBLIC_KEY": "a", "API_PUBLIC_KEY": "b", "BI_PASSWORD": "c"}
    )
    assert skipped_all == [] and len(run_all) == len(s.PLAN)


def test_dry_run_prints_sql_without_secrets_or_connecting(tmp_path, capsys):
    key = tmp_path / "p.pub"
    key.write_text(PEM)
    code = s.main(
        ["--dry-run"],
        env=env(GEARSWAP_DB="TESTDB", PIPELINE_PUBLIC_KEY_FILE=str(key), BI_PASSWORD="super-secret-password-1"),
    )
    out = capsys.readouterr()
    assert code == 0
    assert "CREATE DATABASE IF NOT EXISTS TESTDB" in out.out
    assert "super-secret-password-1" not in out.out + out.err
    assert "MIIBIjANBgkqhkiG9w0BAQEF" not in out.out
    assert "{{" not in out.out


def test_real_run_without_credentials_fails_cleanly(capsys):
    code = s.main([], env={})
    assert code == 2
    assert "error:" in capsys.readouterr().err


def _statements(sql: str) -> list[str]:
    no_comments = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
    return [x.strip() for x in no_comments.split(";") if x.strip()]


def test_privilege_design_in_grants_sql():
    """The API and BI roles must be read-only; only the pipeline role may write."""
    sql = (s.SQL_DIR / "grants/01_grants.sql").read_text(encoding="utf-8")
    stmts = _statements(sql)
    for role in ("GEARSWAP_API_ROLE", "GEARSWAP_BI_ROLE"):
        mine = [x for x in stmts if x.endswith("TO ROLE " + role)]
        assert len(mine) >= 5
        for stmt in mine:
            privileges = stmt.split(" ON ")[0]
            assert not re.search(r"\b(INSERT|UPDATE|DELETE|TRUNCATE|CREATE\w*|ALL|OWNERSHIP)\b", privileges), stmt
            # BI may never see RAW/STAGING/CONTROL; the API only the run-history table in CONTROL
            assert not re.search(r"\.(RAW|STAGING)\b", stmt), stmt
    assert "GRANT SELECT ON TABLE {{DB}}.CONTROL.PIPELINE_RUNS TO ROLE GEARSWAP_API_ROLE" in stmts
    assert not any(".CONTROL" in x for x in stmts if x.endswith("TO ROLE GEARSWAP_BI_ROLE"))
