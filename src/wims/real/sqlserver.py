"""Run the public-records database in a real SQL Server and compare every answer with SQLite and Python.

    python -m wims.real.sqlserver       (needs WIMS_MSSQL_PASSWORD and SQL Server 2022)
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pandas as pd

from ..config import REPORTS_DIR, SQL_DIR
from ..sqlserver import connect, copy_table, recreate_database, run_script, wait_until_ready
from .build import DB

NAME = "WELLS"
# fmt: off
TABLES = ["report_param", "source_file", "well", "steel", "steel_alias", "casing_section", "casing_string", "annulus", "daily_reading",
          "shut_in_test", "resolution", "integrity_case", "priority_rule", "dq_rule", "dq_finding"]
# fmt: on
OPEN_SERIOUS = "c.resolution_code = 'NONE' AND c.severity = 'SERIOUS'"
CASES = "SELECT COUNT(*) FROM pub.integrity_case c JOIN pub.well w ON w.well_id = c.well_id WHERE "
DATA_QUESTIONS = {  # the same questions as config/data_questions.yaml, asked in T-SQL
    "P03": CASES + "c.closed_on < COALESCE(c.detected_on, c.reported_on)",
    "P04": """SELECT COALESCE(SUM(n), 0) FROM (SELECT COUNT(*) AS n FROM pub.integrity_case WHERE closed_on IS NOT NULL
              GROUP BY source_id, closed_on HAVING COUNT(*) >= 100) x""",
    "P05": CASES + "c.resolution_code = 'ENTRY ERROR'",
    "P07": CASES + OPEN_SERIOUS + " AND w.status = 'Abandoned'",
    "P08": CASES + OPEN_SERIOUS + " AND COALESCE(c.shut_in_kpa, 0) = 0 AND COALESCE(c.flow_m3d, 0) = 0",
    "P09": CASES + "c.resolution_code NOT IN ('NONE', 'ENTRY ERROR') AND c.closed_on IS NULL",
    "P10": CASES + "c.detected_on < w.drilled_on",
    "P12": CASES + "c.detected_on IS NULL AND c.closed_on = c.reported_on AND c.resolution_code <> 'ENTRY ERROR'",
}
ORPHAN = """INSERT INTO pub.integrity_case (case_id, source_id, source_row, well_id, case_type, severity, reported_on, resolution_code)
            VALUES (-1, 1, -1, -99, 'VENT FLOW', 'SERIOUS', '2026-01-01', 'NONE')"""


def deploy(sqlite_path: Path = DB) -> dict[str, int]:
    recreate_database(NAME)
    with connect(NAME) as ms, sqlite3.connect(sqlite_path) as lite:
        for script in ("01_schema.sql", "02_views_procs.sql"):
            run_script(ms, SQL_DIR / "public" / "sqlserver" / script)
        return {t: copy_table(lite, ms, f"pub.{t}", t) for t in TABLES}


def compare(sqlite_path: Path = DB) -> dict:
    with sqlite3.connect(sqlite_path) as lite, connect(NAME) as ms:
        cur = ms.cursor()
        questions = {
            rule: {
                "sqlite": lite.execute("SELECT COUNT(*) FROM dq_finding WHERE rule_id = ?", (rule,)).fetchone()[0],
                "sqlserver": _one(cur, sql),
            }
            for rule, sql in DATA_QUESTIONS.items()
        }
        return {
            "limits": _compare_limits(lite, cur),
            "priority": _compare_points(lite, cur),
            "data_quality": {"rules": questions, "different": sum(q["sqlite"] != q["sqlserver"] for q in questions.values())},
            **_try_to_break_it(cur),
            "faults_by_owner": _compare_text("SELECT rule_id, owner, found, wells FROM v_fault_by_owner ORDER BY rule_id", lite, cur),
            "rock_or_pipe": _compare_text("SELECT case_id, reading FROM v_rock_or_pipe ORDER BY case_id", lite, cur),
            "well_file_result_sets": _well_file(lite, cur),
        }


def _one(cur, sql: str):
    cur.execute(sql)
    return cur.fetchone()[0]


def _both(sql: str, lite: sqlite3.Connection, cur) -> tuple[pd.DataFrame, pd.DataFrame]:
    cur.execute(sql.replace(" FROM ", " FROM pub.", 1))
    return pd.read_sql_query(sql, lite), pd.DataFrame(cur.fetchall(), columns=[c[0] for c in cur.description])


def _compare_limits(lite: sqlite3.Connection, cur) -> dict:
    a, b = _both("SELECT annulus_id, limit_psi, governed_by FROM v_annulus_limit ORDER BY annulus_id", lite, cur)
    x, y = a.limit_psi.astype(float).fillna(-1), b.limit_psi.astype(float).fillna(-1)
    different = ((x - y).abs() > 1e-6) | (a.governed_by.fillna("") != b.governed_by.fillna(""))
    return {"compared": len(a), "with_limit": int(a.limit_psi.notna().sum()), "different": int(different.sum())}


def _compare_points(lite: sqlite3.Connection, cur) -> dict:
    a, b = _both("SELECT case_id, days_open, points FROM v_priority ORDER BY case_id", lite, cur)
    if a.case_id.tolist() != b.case_id.tolist():
        return {"compared": len(a), "different": -1}
    different = ((a.points.astype(float) - b.points.astype(float)).abs() > 1e-6) | (a.days_open.astype(int) != b.days_open.astype(int))
    return {"compared": len(a), "different": int(different.sum())}


def _compare_text(sql: str, lite: sqlite3.Connection, cur) -> dict:
    a, b = _both(sql, lite, cur)
    return {"compared": len(a), "different": int((a.astype(str) != b.astype(str)).any(axis=1).sum()) if len(a) == len(b) else -1}


def _try_to_break_it(cur) -> dict:
    """A change of points needs a reason and leaves a trace; a case without a well is refused."""

    def refused(sql: str) -> bool:
        try:
            cur.execute(sql)
            return False
        except Exception:  # noqa: BLE001 - the refusal is the point
            return True

    change = "EXEC pub.usp_ChangePriorityPoints 'FLOW', 'from 300 m3/day', "
    without_reason = refused(change + "25, 'short'")
    cur.execute(change + "25, N'Integration test, value restored below'")
    cur.execute(change + "20, N'Integration test, original value restored'")
    return {
        "change_without_reason_refused": without_reason,
        "changes_logged": _one(cur, "SELECT COUNT(*) FROM pub.priority_rule_log"),
        "orphan_case_refused": refused(ORPHAN),
    }


def _well_file(lite: sqlite3.Connection, cur) -> int:
    """The well file procedure answers with one result set per subject. Returns how many came back."""
    first = lite.execute("SELECT well_ref FROM v_priority ORDER BY points DESC, case_id LIMIT 1").fetchone()[0]
    cur.execute("EXEC pub.usp_WellFile @WellRef = %s", (first,))
    sets = 1
    while cur.nextset():
        sets += 1
    return sets


def main() -> dict:
    from .export import site_db

    version = wait_until_ready().split("\n")[0].strip()
    rows = deploy(site_db())
    result = {"server": version, "rows_loaded": sum(rows.values()), "tables": rows, **compare(site_db())}
    target = REPORTS_DIR / "public" / "sqlserver.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, indent=1))
    return result


if __name__ == "__main__":
    answer = main()
    print(json.dumps(answer, indent=1))
    differs = [k for k, v in answer.items() if isinstance(v, dict) and v.get("different")]
    if differs or not (answer["change_without_reason_refused"] and answer["orphan_case_refused"]):
        raise SystemExit(f"SQL Server does not agree: {', '.join(differs) or 'a rule was not enforced'}")
