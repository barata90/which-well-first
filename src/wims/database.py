"""Build the WIMS database (SQLite) from the source extracts.

Steps, in the order a real load runs:
1. create the schema (tables, constraints, indexes, audit triggers);
2. load reference data from the rule book and master data from WIMS;
3. calculate MAWOP for every annulus (rule engine);
4. load transactions, one ``data_load_batch`` per source file;
5. migrate the legacy onshore logbook (with reconciliation evidence);
6. run the data-quality rules (exceptions register);
7. create the reporting views;
8. compute the well integrity category at every month end.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd

from .config import DB_PATH, RAW_DIR, REPORTS_DIR, SQL_DIR, Config, load_config
from .migration import migrate_logbook
from .quality import run_quality
from .rules import calculate_mawop, categorize_wells

SCHEMA = SQL_DIR / "sqlite" / "schema.sql"
VIEWS = SQL_DIR / "sqlite" / "views.sql"
STATUS_SQL = SQL_DIR / "sqlite" / "integrity_status.sql"


def connect(db_path: Path | str = DB_PATH) -> sqlite3.Connection:
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA foreign_keys = ON")
    return con


def _insert(con: sqlite3.Connection, table: str, df: pd.DataFrame) -> int:
    cols = list(df.columns)
    sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
    data = df.astype(object).where(df.notna(), None).itertuples(index=False, name=None)
    con.executemany(sql, data)
    return len(df)


def _batch(con: sqlite3.Connection, source: str, file: str, received: int, loaded: int) -> int:
    cur = con.execute(
        "INSERT INTO data_load_batch(source_system, source_file, rows_received, rows_loaded, rows_rejected) "
        "VALUES (?,?,?,?,?)", (source, file, received, loaded, received - loaded))
    return int(cur.lastrowid)


def set_as_of(con: sqlite3.Connection, as_of: str | pd.Timestamp, cfg: Config) -> None:
    as_of = pd.Timestamp(as_of).strftime("%Y-%m-%d")
    con.execute("DELETE FROM report_param")
    con.execute("INSERT INTO report_param VALUES (1, ?, ?, ?)",
                (as_of, cfg.pressure["monitor_threshold_psi"], cfg.pressure["approach_ratio_of_mawop"]))


def status_inputs(con: sqlite3.Connection) -> dict[str, pd.DataFrame]:
    """Inputs of the categorization at the current as-of date (read through the views)."""
    q = lambda sql: pd.read_sql_query(sql, con)  # noqa: E731
    return {
        "wells": q("SELECT well_id FROM well"),
        "latest": q("SELECT well_id, annulus_name, pressure_psi, mawop_psi FROM vw_annulus_latest"),
        "anomalies_open": q("SELECT well_id, anomaly_type, envelope, severity, label FROM vw_open_anomaly"),
        "compliance": q("SELECT well_id, element_type, is_overdue FROM vw_test_compliance"),
    }


def compute_status(con: sqlite3.Connection, as_of: str | pd.Timestamp, cfg: Config) -> pd.DataFrame:
    set_as_of(con, as_of, cfg)
    res = categorize_wells(**status_inputs(con), cfg=cfg)
    res.insert(1, "status_date", pd.Timestamp(as_of).strftime("%Y-%m-%d"))
    return res


def sql_status(con: sqlite3.Connection, as_of: str | pd.Timestamp, cfg: Config) -> pd.DataFrame:
    """Same categorization computed by the pure-SQL mirror (used for parity checks)."""
    set_as_of(con, as_of, cfg)
    return pd.read_sql_query(STATUS_SQL.read_text(), con)


def month_ends(cfg: Config) -> list[pd.Timestamp]:
    return list(pd.date_range(cfg.start, cfg.end, freq="ME"))


def build_database(db_path: Path | str = DB_PATH, raw_dir: Path | str = RAW_DIR,
                   cfg: Config | None = None, reports_dir: Path | str = REPORTS_DIR,
                   verbose: bool = True) -> dict:
    cfg = cfg or load_config()
    raw_dir, db_path, reports_dir = Path(raw_dir), Path(db_path), Path(reports_dir)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    (reports_dir / "migration").mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    read = lambda name: pd.read_csv(raw_dir / name)  # noqa: E731
    log: dict = {}

    with closing(connect(db_path)) as con:
        con.executescript(SCHEMA.read_text())

        # ---- reference and master data ------------------------------------
        _insert(con, "field", read("master_field.csv"))
        _insert(con, "facility", read("master_facility.csv"))
        _insert(con, "element_type", cfg.element_types())
        _insert(con, "test_requirement", cfg.test_requirements())
        wells = read("master_well.csv")
        casing = read("master_casing_string.csv")
        annuli = read("master_annulus.csv")
        _insert(con, "well", wells)
        _insert(con, "casing_string", casing)
        mawop = calculate_mawop(annuli, casing, cfg)
        _insert(con, "annulus", annuli.merge(mawop[["annulus_id", "mawop_psi", "mawop_basis"]], on="annulus_id"))
        elements = read("master_barrier_element.csv")
        elements["annulus_id"] = elements["annulus_id"].astype("Int64")
        elements["replaces_element_id"] = elements["replaces_element_id"].astype("Int64")
        _insert(con, "barrier_element", elements.sort_values("element_id"))

        # ---- transactions with load batches --------------------------------
        cond = read("scada_well_daily_condition.csv")
        cond["batch_id"] = _batch(con, "SCADA_HISTORIAN", "scada_well_daily_condition.csv", len(cond), len(cond))
        log["well_daily_condition"] = _insert(con, "well_daily_condition", cond)

        scada = read("scada_annulus_pressure.csv")
        scada["batch_id"] = _batch(con, "SCADA_HISTORIAN", "scada_annulus_pressure.csv", len(scada), len(scada))
        log["scada_readings"] = _insert(con, "annulus_pressure_reading", scada)

        logbook = read("legacy_charlie_annulus_logbook_2024.csv")
        mig = migrate_logbook(logbook, wells, annuli, cfg.go_live_onshore)
        legacy = mig.loaded.copy()
        legacy["batch_id"] = _batch(con, "LEGACY_LOGBOOK", "legacy_charlie_annulus_logbook_2024.csv",
                                    mig.summary["rows_received"], mig.summary["rows_loaded"])
        log["legacy_readings"] = _insert(con, "annulus_pressure_reading", legacy)
        mig.rejects.to_csv(reports_dir / "migration" / "legacy_rejects.csv", index=False)
        mig.reconciliation.to_csv(reports_dir / "migration" / "legacy_reconciliation.csv", index=False)
        (reports_dir / "migration" / "legacy_summary.json").write_text(json.dumps(mig.summary, indent=2))
        log["migration"] = mig.summary

        manual = read("wims_manual_annulus_pressure_2025.csv")
        manual["batch_id"] = _batch(con, "WIMS_ENTRY", "wims_manual_annulus_pressure_2025.csv", len(manual), len(manual))
        log["manual_readings"] = _insert(con, "annulus_pressure_reading", manual)

        log["bleed_events"] = _insert(con, "annulus_bleed_event", read("wims_annulus_bleed_event.csv"))
        log["integrity_tests"] = _insert(con, "integrity_test", read("wims_integrity_test.csv"))
        anomalies = read("wims_anomaly.csv")
        for c in ("element_id", "annulus_id"):
            anomalies[c] = anomalies[c].astype("Int64")
        log["anomalies"] = _insert(con, "anomaly", anomalies)
        wos = read("cmms_work_order.csv")
        _batch(con, "MAINTENANCE_CMMS", "cmms_work_order.csv", len(wos), len(wos))
        log["work_orders"] = _insert(con, "work_order", wos)
        con.commit()

        # ---- data quality, views, status history -----------------------------
        set_as_of(con, cfg.as_of, cfg)
        scorecard = run_quality(con, cfg.as_of.strftime("%Y-%m-%d"))
        con.executescript(VIEWS.read_text())
        history = pd.concat([compute_status(con, d, cfg) for d in month_ends(cfg)], ignore_index=True)
        _insert(con, "well_integrity_status", history[["well_id", "status_date", "category", "rule_code", "rationale"]])
        set_as_of(con, cfg.as_of, cfg)
        con.commit()
        log["dq_exceptions"] = int(scorecard["records_failed"].sum())
        log["status_rows"] = len(history)

    if verbose:
        for k, v in log.items():
            print(f"  {k:22s} {v if not isinstance(v, dict) else json.dumps(v)}")
    return log
