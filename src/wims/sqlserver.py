"""Deploy the WIMS schema to SQL Server, load it from the SQLite build and check parity.

Used by ``scripts/sqlserver_integration.py`` and by the optional pytest
integration test. Needs ``pymssql`` and a reachable SQL Server 2022
(for example the official container image). Connection settings come from
environment variables: WIMS_MSSQL_HOST, WIMS_MSSQL_PORT, WIMS_MSSQL_USER,
WIMS_MSSQL_PASSWORD. Nothing here is needed to run the rest of the project.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import sqlite3
import time
from pathlib import Path

import pandas as pd

from .config import SQL_DIR, Config

# (SQL Server table, SQLite table) in foreign-key order
TABLES = [
    ("ref.field", "field"), ("ref.facility", "facility"), ("ref.element_type", "element_type"),
    ("ref.test_requirement", "test_requirement"), ("wims.well", "well"), ("wims.casing_string", "casing_string"),
    ("wims.annulus", "annulus"), ("wims.barrier_element", "barrier_element"),
    ("audit.data_load_batch", "data_load_batch"), ("wims.well_daily_condition", "well_daily_condition"),
    ("wims.annulus_pressure_reading", "annulus_pressure_reading"), ("wims.annulus_bleed_event", "annulus_bleed_event"),
    ("wims.integrity_test", "integrity_test"), ("wims.anomaly", "anomaly"), ("wims.work_order", "work_order"),
    ("audit.dq_rule", "dq_rule"), ("audit.dq_exception", "dq_exception"),
]
SKIP_COLUMNS = {"audit.dq_exception": {"exception_id"}, "audit.data_load_batch": {"loaded_at"}}


def connect(database: str | None = None, autocommit: bool = True):
    import pymssql

    return pymssql.connect(
        server=os.environ.get("WIMS_MSSQL_HOST", "127.0.0.1"),
        port=int(os.environ.get("WIMS_MSSQL_PORT", "1433")),
        user=os.environ.get("WIMS_MSSQL_USER", "sa"),
        password=os.environ["WIMS_MSSQL_PASSWORD"],
        database=database or "master",
        autocommit=autocommit,
        login_timeout=30,
    )


def wait_until_ready(timeout_s: int = 120) -> str:
    """Return @@VERSION once the server accepts logins."""
    t0 = time.time()
    last = None
    while time.time() - t0 < timeout_s:
        try:
            with connect() as con:
                cur = con.cursor()
                cur.execute("SELECT @@VERSION")
                return cur.fetchone()[0]
        except Exception as exc:  # noqa: BLE001 - server still starting
            last = exc
            time.sleep(3)
    raise RuntimeError(f"SQL Server not reachable after {timeout_s}s: {last}")


def batches(sql: str) -> list[str]:
    """Split a script on GO separator lines, as sqlcmd does."""
    parts = re.split(r"^\s*GO\s*;?\s*$", sql, flags=re.IGNORECASE | re.MULTILINE)
    return [p.strip() for p in parts if p.strip()]


def run_script(con, path: Path) -> int:
    cur = con.cursor()
    n = 0
    for b in batches(path.read_text(encoding="utf-8")):
        cur.execute(b)
        n += 1
    return n


def recreate_database(name: str = "WIMS") -> None:
    with connect() as con:
        cur = con.cursor()
        cur.execute(f"IF DB_ID('{name}') IS NOT NULL BEGIN ALTER DATABASE [{name}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; "
                    f"DROP DATABASE [{name}]; END")
        cur.execute(f"CREATE DATABASE [{name}]")


def _literal(v) -> str:
    if v is None or (isinstance(v, float) and v != v):
        return "NULL"
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, (int, float)):
        return repr(v)
    return "N'" + str(v).replace("'", "''") + "'"


def copy_table(sqlite_con: sqlite3.Connection, ms_con, ms_table: str, lite_table: str, chunk: int = 1000) -> int:
    df = pd.read_sql_query(f"SELECT * FROM {lite_table}", sqlite_con)
    cols = [c for c in df.columns if c not in SKIP_COLUMNS.get(ms_table, set())]
    cur = ms_con.cursor()
    head = f"INSERT INTO {ms_table} ({', '.join(cols)}) VALUES "
    rows = df[cols].astype(object).where(df[cols].notna(), None).itertuples(index=False, name=None)
    buf: list[str] = []
    n = 0
    for r in rows:
        buf.append("(" + ", ".join(_literal(v) for v in r) + ")")
        if len(buf) == chunk:
            cur.execute(head + ", ".join(buf))
            n += len(buf)
            buf = []
    if buf:
        cur.execute(head + ", ".join(buf))
        n += len(buf)
    return n


def load_from_sqlite(sqlite_path: Path, database: str = "WIMS") -> dict[str, int]:
    counts = {}
    with sqlite3.connect(sqlite_path) as lite, connect(database) as ms:
        for ms_table, lite_table in TABLES:
            counts[ms_table] = copy_table(lite, ms, ms_table, lite_table)
    return counts


def deploy(database: str = "WIMS") -> dict[str, int]:
    recreate_database(database)
    with connect(database) as con:
        return {p.name: run_script(con, p) for p in (SQL_DIR / "sqlserver" / "01_schema.sql",
                                                     SQL_DIR / "sqlserver" / "02_views_procs.sql")}


def parity_report(sqlite_path: Path, cfg: Config, month_ends: list[pd.Timestamp], database: str = "WIMS") -> dict:
    """Compare SQL Server results with the Python / SQLite pipeline."""
    out: dict = {}
    with sqlite3.connect(sqlite_path) as lite, connect(database) as ms:
        cur = ms.cursor()
        m = cfg.mawop
        lite_mawop = pd.read_sql_query("SELECT annulus_id, mawop_psi, mawop_basis FROM annulus", lite)
        cur.execute("UPDATE wims.annulus SET mawop_psi = NULL, mawop_basis = NULL")
        cur.execute("EXEC wims.usp_CalculateMAWOP @pct_outer_burst=%s, @pct_next_outer_burst=%s, @pct_inner_collapse=%s",
                    (m["pct_outer_string_burst"], m["pct_next_outer_string_burst"], m["pct_inner_string_collapse"]))
        cur.execute("SELECT annulus_id, CAST(mawop_psi AS FLOAT), mawop_basis FROM wims.annulus")
        ms_mawop = pd.DataFrame(cur.fetchall(), columns=["annulus_id", "mawop_ms", "basis_ms"])
        j = lite_mawop.merge(ms_mawop, on="annulus_id")
        out["mawop_annuli"] = len(j)
        out["mawop_mismatch"] = int(((j["mawop_psi"] - j["mawop_ms"]).abs() > 0.05).sum()
                                    + (j["mawop_basis"] != j["basis_ms"]).sum())

        lite_status = pd.read_sql_query("SELECT well_id, status_date, category, rule_code FROM well_integrity_status", lite)
        mism, checked = 0, 0
        p = cfg.pressure
        for d in month_ends:
            ds = d.strftime("%Y-%m-%d")
            cur.execute("EXEC wims.usp_RefreshWellIntegrityStatus @as_of_date=%s, @monitor_psi=%s, @approach_ratio=%s",
                        (ds, p["monitor_threshold_psi"], p["approach_ratio_of_mawop"]))
            cur.execute("SELECT well_id, category, rule_code FROM wims.well_integrity_status WHERE status_date = %s", (ds,))
            ms_s = pd.DataFrame(cur.fetchall(), columns=["well_id", "category_ms", "rule_code_ms"])
            jj = lite_status[lite_status["status_date"] == ds].merge(ms_s, on="well_id")
            checked += len(jj)
            mism += int(((jj["category"] != jj["category_ms"]) | (jj["rule_code"] != jj["rule_code_ms"])).sum())
        out["status_rows_compared"] = checked
        out["status_mismatch"] = mism

        lite_dq = pd.read_sql_query("SELECT rule_id, COUNT(*) n FROM dq_exception WHERE rule_id IN "
                                    "('DQ01','DQ02','DQ05','DQ06','DQ07') GROUP BY rule_id", lite).set_index("rule_id")["n"]
        cur.execute("EXEC wims.usp_RunDataQualityChecks @as_of_date=%s", (cfg.as_of.strftime("%Y-%m-%d"),))
        cur.execute("SELECT rule_id, COUNT(*) FROM audit.dq_exception WHERE rule_id IN "
                    "('DQ01','DQ02','DQ05','DQ06','DQ07') GROUP BY rule_id")
        ms_dq = dict(cur.fetchall())
        out["dq_counts"] = {r: {"python_sqlite": int(lite_dq.get(r, 0)), "tsql": int(ms_dq.get(r, 0))} for r in sorted(lite_dq.index)}
        out["dq_mismatch"] = sum(v["python_sqlite"] != v["tsql"] for v in out["dq_counts"].values())

        # audit trigger: a corrected test result must leave a trace (rolled back afterwards)
        ms.autocommit(False)
        cur.execute("SELECT TOP (1) test_id FROM wims.integrity_test ORDER BY test_id")
        tid = cur.fetchone()[0]
        cur.execute("UPDATE wims.integrity_test SET leak_rate = leak_rate + 1 WHERE test_id = %s", (tid,))
        cur.execute("SELECT COUNT(*) FROM audit.change_log WHERE table_name = 'wims.integrity_test' AND record_key = %s",
                    (str(tid),))
        out["audit_trigger_rows"] = int(cur.fetchone()[0])
        ms.rollback()
        ms.autocommit(True)

        # a broken foreign key must be refused
        try:
            cur.execute("INSERT INTO wims.annulus_pressure_reading (reading_id, annulus_id, reading_date, pressure_psi, "
                        "source, batch_id) VALUES (999999999, 999999, '2025-01-01', 10, 'SCADA', 1)")
            out["fk_enforced"] = False
        except Exception:  # noqa: BLE001
            out["fk_enforced"] = True
        cur.execute("SELECT @@VERSION")
        out["server_version"] = cur.fetchone()[0].splitlines()[0]
        out["checked_at"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return out
